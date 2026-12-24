from django import template
from django.utils.safestring import mark_safe

from core.money import indian_number

register = template.Library()

# Lucide "indian-rupee" icon, inline SVG so it inherits text color/size.
_RUPEE_ICON = (
    '<svg class="inr-ic" viewBox="0 0 24 24" width="1em" height="1em" '
    'fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" '
    'role="img" aria-label="Rupee" focusable="false">'
    '<path d="m14 20-8-8h4c5.333 0 5.333-8 0-8"/>'
    '<path d="M6 4h12"/><path d="M6 8h12"/>'
    "</svg>"
)


@register.filter(name="inr")
def inr_filter(value, decimals=None):
    """Render a numeric amount with Indian comma grouping (no symbol)."""
    return indian_number(value, decimals)


@register.simple_tag
def inr_icon():
    """Inline SVG rupee icon used in place of the text currency symbol."""
    return mark_safe(_RUPEE_ICON)
