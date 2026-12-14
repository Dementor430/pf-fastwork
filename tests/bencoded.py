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


def info_bytes(torrent):
    at = 1
    while torrent[at : at + 1] != b"e":
        key_end = _end_of_value(torrent, at)
        value_end = _end_of_value(torrent, key_end)
        if torrent[at:key_end] == b"4:info":
            return torrent[key_end:value_end]
        at = value_end
    raise ValueError("the torrent has no info dictionary")
