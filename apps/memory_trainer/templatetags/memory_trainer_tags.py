from django import template

register = template.Library()


@register.filter
def mmss(seconds):
    """83.25 -> '1:23.3'."""
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        return ''
    minutes, rest = divmod(seconds, 60)
    return f'{int(minutes)}:{rest:04.1f}'


@register.filter
def pass_label(name, pass_no):
    from ..score_import.build import pass_label as label
    return label(name, int(pass_no or 1))


@register.filter
def getfield(form, name):
    return form[name]


@register.filter
def ordinal_time(pass_no):
    """2 -> 'second time'."""
    from ..score_import.build import PASS_WORDS
    n = int(pass_no or 1)
    return f"{PASS_WORDS.get(n, f'{n}th')} time"
