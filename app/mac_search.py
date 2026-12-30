"""Conservative MAC table search over report evidence, including legacy reports."""
import re

MAC = re.compile(r'^(?:[0-9a-f]{4}\.){2}[0-9a-f]{4}$|^(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}$|^[0-9a-f]{12}$', re.I)
ROW = re.compile(r'^\s*\*?\s*(\d+)\s+([0-9a-f]{4}(?:\.[0-9a-f]{4}){2})\s+\S+\s+(.+?)\s*$', re.I)


def normalize(value):
    if not MAC.fullmatch(value.strip()):
        raise ValueError('Invalid MAC address')
    return re.sub(r'[^0-9a-f]', '', value.lower())


def observations(markdown, query, report_id):
    wanted = normalize(query)
    result = []
    # Search raw evidence, retaining original report line numbers. Match rows only;
    # this also supports legacy show tech-support reports.
    for number, line in enumerate(markdown.splitlines(), 1):
        match = ROW.match(line)
        if match and normalize(match.group(2)) == wanted:
            result.append({'vlan': match.group(1), 'ports': match.group(3), 'report_id': report_id,
                           'line': number, 'evidence': line.strip(), 'classification': 'unknown'})
    return result
