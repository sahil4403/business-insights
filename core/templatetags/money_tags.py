from django import template
from django.utils.safestring import mark_safe

from core.money import indian_number

register = template.Library()

# Plain rupee symbol (U+20B9) wrapped for consistent font/alignment across app.
_RUPEE_ICON = '<span class="inr-sym" aria-hidden="true">&#x20B9;</span>'


@register.filter(name="inr")
def inr_filter(value, decimals=None):
    """Render a numeric amount with Indian comma grouping (no symbol)."""
    return indian_number(value, decimals)


@register.simple_tag
def inr_icon():
    """Rupee symbol used before amounts (plain text for reliable alignment)."""
    return mark_safe(_RUPEE_ICON)
