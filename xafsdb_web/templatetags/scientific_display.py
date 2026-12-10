"""Display scientific values without altering the underlying measurements."""
import re

from django import template
from django.template.defaultfilters import floatformat

register = template.Library()
EXTRA_DECIMALS = re.compile(r"(?<![\w.])[+-]?\d+\.\d{3,}(?![\w.])")


@register.filter
def limit_decimals(value):
    """Round decimal values embedded in a scientific field to two places."""
    return EXTRA_DECIMALS.sub(lambda match: floatformat(match.group(), "2u"), str(value))
