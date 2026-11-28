from django import template

register = template.Library()


@register.inclusion_tag('private_teaching/partials/setup_card.html', takes_context=True)
def teacher_setup_card(context):
    """Setup progress card for teachers who still have setup steps of their own to do."""
    user = context.get('user')
    profile = getattr(user, 'profile', None) if user is not None else None
    if not (profile and profile.is_teacher):
        return {'setup': None}
    from apps.private_teaching.setup import setup_summary
    setup = setup_summary(user)
    return {'setup': None if setup['teacher_complete'] else setup}
