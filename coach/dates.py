import re
from datetime import date, timedelta

def date_ranges(question, today=None):
    today = today or date.today()
    # 中文字符也属于正则的单词字符，不能用 \b 匹配中文旁边的日期。
    # 先找日期形状，再严格校验，避免不规范日期被静默忽略。
    question = question.replace('\u9031', '周').replace('\u9019', '这')
    explicit = re.findall(r'(?<![0-9])[0-9]{4}-[0-9]+-[0-9]+(?![0-9])', question)
    if explicit:
        if len(explicit) > 2:
            raise ValueError('请每次提供一个日期范围')
        if any(not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', v) for v in explicit):
            raise ValueError('请使用 YYYY-MM-DD 日期格式')
        dates = [date.fromisoformat(v) for v in explicit]
        if dates[0] > dates[-1]:
            raise ValueError('开始日期不能晚于结束日期')
        return [(str(dates[0]), str(dates[-1]))]
    monday = today - timedelta(days=today.weekday())
    ranges = []
    if '本周' in question or '这周' in question:
        ranges.append((str(monday), str(today)))
    if '上周' in question:
        ranges.append((str(monday-timedelta(days=7)), str(monday-timedelta(days=1))))
    days = re.search(r'(?:最近|近)([0-9]+)天', question)
    if days:
        count = int(days[1])
        if not 1 <= count <= 366:
            raise ValueError('最近天数须为1至366')
        return [(str(today-timedelta(days=count-1)), str(today))]
    if ranges:
        return ranges
    if any(word in question for word in ('月', '去年', '昨天', '前天', '前周')):
        raise ValueError('该时间表达暂不支持，请使用 YYYY-MM-DD 明确起止日期')
    return [(str(today-timedelta(days=27)), str(today))]
