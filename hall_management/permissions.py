def can_delete_records(user):
    return user.is_authenticated and (
        user.is_superuser
        or user.groups.filter(name__iexact='Hall Owner').exists()
    )
