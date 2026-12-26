import copy
import json
import sys
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from coach import weather as w

FIELDS = (
    'temperature_2m_max',
    'temperature_2m_min',
    'precipitation_probability_max',
    'weather_code',
    'wind_speed_10m_max',
)
UNITS = {
    'temperature_2m_max': '°C',
    'temperature_2m_min': '°C',
    'precipitation_probability_max': '%',
    'weather_code': 'wmo code',
    'wind_speed_10m_max': 'km/h',
}

def geocode_payload(**overrides):
    item = {
        'name': '济南',
        'admin1': '山东省',
        'country': '中国',
        'latitude': 36.65,
        'longitude': 117.12,
        'timezone': 'Asia/Shanghai',
    }
    item.update(overrides)
    return {'results': [item]}

def forecast_payload():
    return {
        'timezone': 'Asia/Shanghai',
        'daily': {
            'time': ['2026-12-24', '2026-12-25'],
            'temperature_2m_max': [6.0, 8.0],
            'temperature_2m_min': [-3.0, -2.0],
            'precipitation_probability_max': [10, 20],
            'weather_code': [2, 3],
            'wind_speed_10m_max': [10.0, 12.0],
        },
        'daily_units': dict(UNITS),
    }

class FakeFetcher:
    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []

    def __call__(self, url):
        if len(self.urls) >= len(self.responses):
            raise AssertionError('unexpected extra fetch')
        self.urls.append(url)
        response = self.responses[len(self.urls) - 1]
        if isinstance(response, Exception):
            raise response
        return response

class FakeResponse:
    def __init__(self, data):
        self.data = data
        self.read_sizes = []

    def read(self, size):
        self.read_sizes.append(size)
        return self.data[:size]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

class FakeOpener:
    def __init__(self, data):
        self.response = FakeResponse(data)
        self.calls = []

    def open(self, request, timeout=None):
        self.calls.append((request, timeout))
        return self.response

class WeatherTests(unittest.TestCase):
    def test_weather_today_success(self):
        fetch = FakeFetcher([geocode_payload(), forecast_payload()])
        fact = w.get_weather('济南', 'today', fetch_json=fetch)
        self.assertEqual(len(fetch.urls), 2)
        self.assertEqual(fact, {
            'tool': 'weather',
            'status': 'ok',
            'source': 'Open-Meteo',
            'requested_city': '济南',
            'day': 'today',
            'location': {
                'name': '济南',
                'admin1': '山东省',
                'country': '中国',
                'latitude': 36.65,
                'longitude': 117.12,
                'timezone': 'Asia/Shanghai',
            },
            'date': '2026-12-24',
            'daily': {
                'temperature_2m_max': 6.0,
                'temperature_2m_min': -3.0,
                'precipitation_probability_max': 10,
                'weather_code': 2,
                'wind_speed_10m_max': 10.0,
            },
            'units': dict(UNITS),
            'missing_fields': [],
            'note': '天气为预报，不是实测，也不是安全保证。日期按预报地点当地时区。',
        })

    def test_weather_tomorrow_success(self):
        forecast = forecast_payload()
        forecast['daily']['time'] = ['2027-01-01', '2027-01-02']
        fetch = FakeFetcher([geocode_payload(), forecast])
        fact = w.get_weather('济南', 'tomorrow', fetch_json=fetch)
        self.assertEqual(fact['status'], 'ok')
        self.assertEqual(fact['day'], 'tomorrow')
        self.assertEqual(fact['date'], '2027-01-02')
        self.assertEqual(fact['daily']['temperature_2m_max'], 8.0)
        self.assertEqual(fact['daily']['temperature_2m_min'], -2.0)
        self.assertEqual(fact['daily']['precipitation_probability_max'], 20)
        self.assertEqual(fact['daily']['weather_code'], 3)
        self.assertEqual(fact['daily']['wind_speed_10m_max'], 12.0)

    def test_weather_request_contract(self):
        fetch = FakeFetcher([geocode_payload(), forecast_payload()])
        w.get_weather('济南', 'tomorrow', fetch_json=fetch)
        self.assertEqual(len(fetch.urls), 2)
        geocode_url, forecast_url = fetch.urls
        parsed_geo = urllib.parse.urlparse(geocode_url)
        self.assertEqual(parsed_geo.scheme, 'https')
        self.assertEqual(parsed_geo.netloc, 'geocoding-api.open-meteo.com')
        self.assertEqual(parsed_geo.path, '/v1/search')
        geo_query = urllib.parse.parse_qs(parsed_geo.query)
        self.assertEqual(geo_query, {
            'name': ['济南'],
            'count': ['5'],
            'language': ['zh'],
            'format': ['json'],
        })
        self.assertIn('name=%E6%B5%8E%E5%8D%97', geocode_url)
        parsed_forecast = urllib.parse.urlparse(forecast_url)
        self.assertEqual(parsed_forecast.scheme, 'https')
        self.assertEqual(parsed_forecast.netloc, 'api.open-meteo.com')
        self.assertEqual(parsed_forecast.path, '/v1/forecast')
        forecast_query = urllib.parse.parse_qs(parsed_forecast.query)
        self.assertEqual(forecast_query, {
            'latitude': ['36.65'],
            'longitude': ['117.12'],
            'daily': [','.join(FIELDS)],
            'timezone': ['auto'],
            'forecast_days': ['2'],
            'temperature_unit': ['celsius'],
            'wind_speed_unit': ['kmh'],
        })

    def test_weather_no_location(self):
        cases = [
            {},
            {'results': []},
            {'results': None},
            {'results': [{'name': '青岛', 'latitude': 36.0, 'longitude': 120.0}]},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                fetch = FakeFetcher([payload])
                fact = w.get_weather('济南', 'today', fetch_json=fetch)
                self.assertEqual(len(fetch.urls), 1)
                self.assertEqual(fact['status'], 'unavailable')
                self.assertEqual(fact['reason'], 'location_not_found')
                self.assertEqual(fact['message'], '未找到唯一匹配城市，请明确城市名称。')
                self.assertNotIn('daily', fact)
                self.assertNotIn('date', fact)
                self.assertNotIn('location', fact)

    def test_weather_ambiguous_location(self):
        payload = {'results': [
            {'name': '济南', 'latitude': 36.65, 'longitude': 117.12},
            {'name': '济南市', 'latitude': 36.70, 'longitude': 117.20},
        ]}
        fetch = FakeFetcher([payload])
        fact = w.get_weather('济南', 'today', fetch_json=fetch)
        self.assertEqual(len(fetch.urls), 1)
        self.assertEqual(fact['status'], 'unavailable')
        self.assertEqual(fact['reason'], 'ambiguous_location')
        self.assertNotIn('daily', fact)
        self.assertNotIn('location', fact)

    def test_weather_invalid_location(self):
        cases = [
            {'latitude': True},
            {'longitude': False},
            {'latitude': 91},
            {'latitude': -90.1},
            {'longitude': 181},
            {'longitude': -180.1},
            {'latitude': float('nan')},
            {'longitude': float('inf')},
            {'latitude': '36.65'},
            {'latitude': None},
            {'admin1': 123},
            {'country': ['中国']},
        ]
        for overrides in cases:
            with self.subTest(overrides=overrides):
                fetch = FakeFetcher([geocode_payload(**overrides)])
                fact = w.get_weather('济南', 'today', fetch_json=fetch)
                self.assertEqual(len(fetch.urls), 1)
                self.assertEqual(fact['status'], 'unavailable')
                self.assertEqual(fact['reason'], 'invalid_response')
        malformed = [
            {'results': 'not-a-list'},
            {'results': ['not-an-object']},
            {'results': [{'name': 123, 'latitude': 36.65, 'longitude': 117.12}]},
        ]
        for payload in malformed:
            with self.subTest(payload=payload):
                fetch = FakeFetcher([payload])
                fact = w.get_weather('济南', 'today', fetch_json=fetch)
                self.assertEqual(len(fetch.urls), 1)
                self.assertEqual(fact['reason'], 'invalid_response')

    def test_weather_partial_missing(self):
        forecast = forecast_payload()
        forecast['daily']['precipitation_probability_max'][0] = None
        fetch = FakeFetcher([geocode_payload(), forecast])
        fact = w.get_weather('济南', 'today', fetch_json=fetch)
        self.assertEqual(fact['status'], 'ok')
        self.assertIsNone(fact['daily']['precipitation_probability_max'])
        self.assertEqual(fact['missing_fields'], ['precipitation_probability_max'])
        self.assertEqual(len(fetch.urls), 2)
        all_null = forecast_payload()
        for field in FIELDS:
            all_null['daily'][field][0] = None
        fetch = FakeFetcher([geocode_payload(), all_null])
        fact = w.get_weather('济南', 'today', fetch_json=fetch)
        self.assertEqual(fact['status'], 'unavailable')
        self.assertEqual(fact['reason'], 'invalid_response')
        self.assertNotIn('daily', fact)

    def test_weather_bad_forecast(self):
        def set_daily(field, values):
            def mutate(data):
                data['daily'][field] = values
            return mutate

        mutations = [
            lambda d: d['daily'].pop('weather_code'),
            lambda d: d.pop('daily_units'),
            lambda d: d['daily'].pop('time'),
            lambda d: d['daily'].__setitem__('time', ['2026-12-24']),
            lambda d: d['daily'].__setitem__('time', ['2026-12-24', '2026-12-26']),
            lambda d: d['daily'].__setitem__('time', ['2026-02-30', '2026-03-01']),
            lambda d: d['daily'].__setitem__('time', ['2026/12/24', '2026/12/25']),
            lambda d: d['daily'].__setitem__('wind_speed_10m_max', [10.0]),
            lambda d: d['daily'].__setitem__('wind_speed_10m_max', [10.0, 12.0, 14.0]),
            lambda d: d['daily_units'].__setitem__('temperature_2m_max', '°F'),
            lambda d: d['daily_units'].__setitem__('precipitation_probability_max', 'percent'),
            lambda d: d['daily_units'].__setitem__('weather_code', 'code'),
            lambda d: d['daily'].__setitem__('temperature_2m_max', [float('nan'), 8.0]),
            lambda d: d['daily'].__setitem__('temperature_2m_min', [-3.0, '-2.0']),
            lambda d: d['daily'].__setitem__('wind_speed_10m_max', [True, 12.0]),
            lambda d: d['daily'].__setitem__('precipitation_probability_max', [101, 20]),
            lambda d: d['daily'].__setitem__('precipitation_probability_max', [-1, 20]),
            lambda d: d['daily'].__setitem__('wind_speed_10m_max', [-1.0, 12.0]),
            lambda d: d['daily'].__setitem__('temperature_2m_min', [-3.0, 9.0]),
            lambda d: d['daily'].__setitem__('weather_code', [True, 3]),
            lambda d: d['daily'].__setitem__('weather_code', [-1, 3]),
            lambda d: d['daily'].__setitem__('weather_code', [3.0, 3]),
            lambda d: d['daily'].__setitem__('weather_code', ['3', 3]),
            lambda d: d.__setitem__('timezone', ''),
            lambda d: d.__setitem__('timezone', None),
            lambda d: d['daily'].__setitem__('temperature_2m_min', None),
        ]
        for index, mutate in enumerate(mutations):
            with self.subTest(index=index):
                forecast = forecast_payload()
                mutate(forecast)
                fetch = FakeFetcher([geocode_payload(), forecast])
                fact = w.get_weather('济南', 'today', fetch_json=fetch)
                self.assertEqual(fact['status'], 'unavailable')
                self.assertEqual(fact['reason'], 'invalid_response')
                self.assertEqual(len(fetch.urls), 2)

    def test_weather_provider_error(self):
        cases = [
            ([OSError('secret https://internal.example'), ], 'geocode'),
            ([TimeoutError('secret timeout')], 'geocode'),
            ([geocode_payload(), OSError('secret forecast http://x')], 'forecast'),
            ([geocode_payload(), TimeoutError('secret forecast timeout')], 'forecast'),
            ([{'error': True, 'reason': 'secret third party'}, ], 'geocode'),
            ([geocode_payload(), {'error': True, 'reason': 'secret third party'}], 'forecast'),
        ]
        for responses, stage in cases:
            with self.subTest(stage=stage, responses=responses):
                fetch = FakeFetcher(responses)
                fact = w.get_weather('济南', 'tomorrow', fetch_json=fetch)
                self.assertEqual(fact['status'], 'unavailable')
                self.assertEqual(fact['reason'], 'provider_error')
                self.assertEqual(len(fetch.urls), len(responses))
                serialized = json.dumps(fact, ensure_ascii=False)
                self.assertNotIn('secret', serialized)
                self.assertNotIn('http', serialized)
                self.assertEqual(fact['message'], w._MESSAGES['provider_error'])

    def test_weather_fetch_limits(self):
        url = 'https://geocoding-api.open-meteo.com/v1/search?name=%E6%B5%8E%E5%8D%97&count=5&language=zh&format=json'
        opener = FakeOpener('{"ok":"济南"}'.encode('utf-8'))
        with patch('coach.weather.urllib.request.build_opener', return_value=opener) as build:
            result = w.fetch_json(url)
        self.assertEqual(result, {'ok': '济南'})
        build.assert_called_once()
        handler = build.call_args.args[0]
        self.assertIsInstance(handler, urllib.request.HTTPRedirectHandler)
        with self.assertRaises(urllib.error.URLError):
            handler.redirect_request(urllib.request.Request(url), None, 302, 'Found', {}, 'https://evil.example/')
        self.assertEqual(len(opener.calls), 1)
        request, timeout = opener.calls[0]
        self.assertEqual(timeout, 8)
        self.assertEqual(request.get_method(), 'GET')
        self.assertEqual(opener.response.read_sizes, [256 * 1024 + 1])
        bad_payloads = [
            b'x' * (256 * 1024 + 1),
            b'{bad',
            b'{"x": NaN}',
            b'{"x": 1, "x": 2}',
            b'[]',
            b'\xff\xfe',
        ]
        for payload in bad_payloads:
            with self.subTest(size=len(payload), head=payload[:12]):
                opening = FakeOpener(payload)
                with patch('coach.weather.urllib.request.build_opener', return_value=opening):
                    with self.assertRaises(ValueError):
                        w.fetch_json(url)
                self.assertEqual(opening.response.read_sizes, [256 * 1024 + 1])
        with patch('coach.weather.urllib.request.build_opener') as build_bad:
            with self.assertRaises(ValueError):
                w.fetch_json('https://evil.example/weather')
            build_bad.assert_not_called()

    def test_weather_invalid_args(self):
        fetch = FakeFetcher([])
        invalid_cities = ['', '   ', '济南,青岛', '济\n南', '济南/青岛', '济南' * 41, 123, None, '济南\x00', '济南\u200b']
        for city in invalid_cities:
            with self.subTest(city=city):
                with self.assertRaises(ValueError):
                    w.get_weather(city, 'today', fetch_json=fetch)
        invalid_days = ['yesterday', 'todaytomorrow', '', 'Today', '明天', None, 3]
        for day in invalid_days:
            with self.subTest(day=day):
                with self.assertRaises(ValueError):
                    w.get_weather('济南', day, fetch_json=fetch)
        self.assertEqual(fetch.urls, [])


if __name__ == '__main__':
    unittest.main()
