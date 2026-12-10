"""Display scientific values without altering the underlying measurements."""
import re
from decimal import Decimal, InvalidOperation, ROUND_CEILING

from django import template
from django.template.defaultfilters import floatformat

register = template.Library()
EXTRA_DECIMALS = re.compile(r"(?<![\w.])[+-]?\d+\.\d{3,}(?![\w.])")


@register.filter
def limit_decimals(value):
    """Round decimal values embedded in a scientific field to two places."""
    return EXTRA_DECIMALS.sub(lambda match: floatformat(match.group(), "2u"), str(value))

@register.filter
def round_edge_step_up(value):
    """Round the public edge-step display toward positive infinity."""
    try:
        step = Decimal(str(value))
        if step.is_finite():
            return format(step.quantize(Decimal("0.01"), rounding=ROUND_CEILING), "f")
    except InvalidOperation:
        return value
    return value
