def page_number(value):
    if value and value.isascii() and value.isdecimal() and len(value) <= 4 and 1 <= int(value) <= 9999:
        return int(value)
    return 1
