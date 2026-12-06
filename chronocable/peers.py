from .values import array, fields, identifier, text, unique


def peers(raw):
    rows = []
    for item in array(raw, 1, 32, '来源'):
        fields(item, 'id label upstream link', '来源')
        rows.append({
            'id': identifier(item['id'], '来源 ID'),
            'label': text(item['label'], '来源名称'),
            'upstream': identifier(item['upstream'], '上游相关域'),
            'link': identifier(item['link'], '链路'),
        })
    return dict(sorted(unique(rows, '来源').items()))
