import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

from .planner import validate_city, validate_day

_MAX_RESPONSE_BYTES = 256 * 1024
_TIMEOUT_SECONDS = 8
_FORECAST_FIELDS = (
    'temperature_2m_max',
    'temperature_2m_min',
    'precipitation_probability_max',
    'weather_code',
    'wind_speed_10m_max',
)
_ALLOWED_ENDPOINTS = {
    ('https', 'geocoding-api.open-meteo.com', '/v1/search'),
    ('https', 'api.open-meteo.com', '/v1/forecast'),
}
_MESSAGES = {
    'location_not_found': '未找到唯一匹配城市，请明确城市名称。',
    'ambiguous_location': '找到多个匹配城市，请使用更具体且能精确匹配的城市名。',
    'provider_error': '天气服务暂时不可用，请稍后再试。',
    'invalid_response': '天气服务返回的数据无效。',
}

class _RejectRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.URLError('redirect refused')

def fetch_json(url: str) -> dict:
    parsed = urllib.parse.urlparse(url)
    if (parsed.scheme, parsed.netloc, parsed.path) not in _ALLOWED_ENDPOINTS:
        raise ValueError('请求地址不在允许范围')
    request = urllib.request.Request(url, method='GET')
    opener = urllib.request.build_opener(_RejectRedirect())
    with opener.open(request, timeout=_TIMEOUT_SECONDS) as response:
        raw = response.read(_MAX_RESPONSE_BYTES + 1)
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise ValueError('响应超过大小限制')
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise ValueError('响应编码无效') from exc
    def reject_constant(value):
        raise ValueError('响应包含非法数值')
    def reject_duplicates(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('响应包含重复键')
            result[key] = value
        return result
    try:
        payload = json.loads(text, parse_constant=reject_constant, object_pairs_hook=reject_duplicates)
    except json.JSONDecodeError as exc:
        raise ValueError('响应不是合法 JSON') from exc
    if not isinstance(payload, dict):
        raise ValueError('响应不是 JSON 对象')
    return payload

def _unavailable(city, day, reason):
    return {
        'tool': 'weather',
        'status': 'unavailable',
        'source': 'Open-Meteo',
        'requested_city': city,
        'day': day,
        'reason': reason,
        'message': _MESSAGES[reason],
    }

def _finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

def _normalize_place(name):
    normalized = name.strip().casefold()
    if normalized.endswith('市'):
        normalized = normalized[:-1]
    return normalized

def _geocode_url(city):
    query = urllib.parse.urlencode({'name': city, 'count': 5, 'language': 'zh', 'format': 'json'})
    return 'https://geocoding-api.open-meteo.com/v1/search?' + query

def _forecast_url(latitude, longitude):
    query = urllib.parse.urlencode({
        'latitude': latitude,
        'longitude': longitude,
        'daily': ','.join(_FORECAST_FIELDS),
        'timezone': 'auto',
        'forecast_days': 2,
        'temperature_unit': 'celsius',
        'wind_speed_unit': 'kmh',
    })
    return 'https://api.open-meteo.com/v1/forecast?' + query

def _select_location(data, city):
    if not isinstance(data, dict):
        return None, 'invalid_response'
    if 'results' not in data or data['results'] is None:
        return None, 'location_not_found'
    results = data['results']
    if not isinstance(results, list):
        return None, 'invalid_response'
    if not results:
        return None, 'location_not_found'
    wanted = _normalize_place(city)
    matches = []
    for item in results:
        if not isinstance(item, dict) or not isinstance(item.get('name'), str):
            return None, 'invalid_response'
        if _normalize_place(item['name']) == wanted:
            matches.append(item)
    if not matches:
        return None, 'location_not_found'
    if len(matches) > 1:
        return None, 'ambiguous_location'
    candidate = matches[0]
    latitude = candidate.get('latitude')
    longitude = candidate.get('longitude')
    if not _finite_number(latitude) or not _finite_number(longitude):
        return None, 'invalid_response'
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        return None, 'invalid_response'
    for optional in ('admin1', 'country'):
        value = candidate.get(optional)
        if value is not None and not isinstance(value, str):
            return None, 'invalid_response'
    return candidate, None

def _valid_unit(field, unit):
    if not isinstance(unit, str):
        return False
    if field == 'weather_code':
        return unit.strip().casefold() == 'wmo code'
    expected = {
        'temperature_2m_max': '°C',
        'temperature_2m_min': '°C',
        'precipitation_probability_max': '%',
        'wind_speed_10m_max': 'km/h',
    }[field]
    return unit.strip() == expected

def _valid_forecast_value(field, value):
    if value is None:
        return True
    if field == 'weather_code':
        return type(value) is int and value >= 0
    if not _finite_number(value):
        return False
    if field == 'precipitation_probability_max':
        return 0 <= value <= 100
    if field == 'wind_speed_10m_max':
        return value >= 0
    return True

def _parse_forecast(data, city, day):
    if not isinstance(data, dict):
        return None, 'invalid_response'
    timezone = data.get('timezone')
    if not isinstance(timezone, str) or not timezone.strip():
        return None, 'invalid_response'
    daily = data.get('daily')
    units = data.get('daily_units')
    if not isinstance(daily, dict) or not isinstance(units, dict):
        return None, 'invalid_response'
    times = daily.get('time')
    if not isinstance(times, list) or len(times) != 2:
        return None, 'invalid_response'
    parsed_times = []
    for item in times:
        if not isinstance(item, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', item):
            return None, 'invalid_response'
        try:
            parsed_times.append(date.fromisoformat(item))
        except ValueError:
            return None, 'invalid_response'
    if parsed_times[1] - parsed_times[0] != timedelta(days=1):
        return None, 'invalid_response'
    for field in _FORECAST_FIELDS:
        if not _valid_unit(field, units.get(field)):
            return None, 'invalid_response'
        values = daily.get(field)
        if not isinstance(values, list) or len(values) != len(times):
            return None, 'invalid_response'
        if any(not _valid_forecast_value(field, value) for value in values):
            return None, 'invalid_response'
    for index in range(2):
        high = daily['temperature_2m_max'][index]
        low = daily['temperature_2m_min'][index]
        if high is not None and low is not None and high < low:
            return None, 'invalid_response'
    index = 0 if day == 'today' else 1
    missing_fields = [field for field in _FORECAST_FIELDS if daily[field][index] is None]
    if len(missing_fields) == len(_FORECAST_FIELDS):
        return None, 'invalid_response'
    return {
        'timezone': timezone,
        'date': times[index],
        'daily': {field: daily[field][index] for field in _FORECAST_FIELDS},
        'units': {field: units[field] for field in _FORECAST_FIELDS},
        'missing_fields': missing_fields,
    }, None

def get_weather(city: str, day: str, *, fetch_json=None) -> dict:
    city = validate_city(city)
    day = validate_day(day)
    fetch = globals()['fetch_json'] if fetch_json is None else fetch_json
    try:
        geocoding = fetch(_geocode_url(city))
    except (OSError, TimeoutError):
        return _unavailable(city, day, 'provider_error')
    except ValueError:
        return _unavailable(city, day, 'invalid_response')
    if isinstance(geocoding, dict) and geocoding.get('error'):
        return _unavailable(city, day, 'provider_error')
    candidate, reason = _select_location(geocoding, city)
    if reason:
        return _unavailable(city, day, reason)
    try:
        forecast = fetch(_forecast_url(candidate['latitude'], candidate['longitude']))
    except (OSError, TimeoutError):
        return _unavailable(city, day, 'provider_error')
    except ValueError:
        return _unavailable(city, day, 'invalid_response')
    if isinstance(forecast, dict) and forecast.get('error'):
        return _unavailable(city, day, 'provider_error')
    parsed, reason = _parse_forecast(forecast, city, day)
    if reason:
        return _unavailable(city, day, reason)
    return {
        'tool': 'weather',
        'status': 'ok',
        'source': 'Open-Meteo',
        'requested_city': city,
        'day': day,
        'location': {
            'name': candidate['name'],
            'admin1': candidate.get('admin1'),
            'country': candidate.get('country'),
            'latitude': candidate['latitude'],
            'longitude': candidate['longitude'],
            'timezone': parsed['timezone'],
        },
        'date': parsed['date'],
        'daily': parsed['daily'],
        'units': parsed['units'],
        'missing_fields': parsed['missing_fields'],
        'note': '天气为预报，不是实测，也不是安全保证。日期按预报地点当地时区。',
    }
