def _end_of_value(data, at):
    lead = data[at : at + 1]
    if lead == b"i":
        return data.index(b"e", at) + 1
    if lead in (b"l", b"d"):
        at += 1
        while data[at : at + 1] != b"e":
            at = _end_of_value(data, at)
        return at + 1
    colon = data.index(b":", at)
    return colon + 1 + int(data[at:colon])


def _decode(data, at):
    lead = data[at : at + 1]
    if lead == b"i":
        end = data.index(b"e", at)
        return int(data[at + 1 : end]), end + 1
    if lead == b"l":
        items, at = [], at + 1
        while data[at : at + 1] != b"e":
            item, at = _decode(data, at)
            items.append(item)
        return items, at + 1
    if lead == b"d":
        entries, at = {}, at + 1
        while data[at : at + 1] != b"e":
            key, at = _decode(data, at)
            entries[key], at = _decode(data, at)
        return entries, at + 1
    colon = data.index(b":", at)
    end = colon + 1 + int(data[at:colon])
    return data[colon + 1 : end], end


def decode(data):
    value, end = _decode(data, 0)
    if end != len(data):
        raise ValueError("trailing bytes after the bencoded value")
    return value


def info_bytes(torrent):
    at = 1
    while torrent[at : at + 1] != b"e":
        key_end = _end_of_value(torrent, at)
        value_end = _end_of_value(torrent, key_end)
        if torrent[at:key_end] == b"4:info":
            return torrent[key_end:value_end]
        at = value_end
    raise ValueError("the torrent has no info dictionary")
