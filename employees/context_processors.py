def user_role(request):
    if request.user.is_authenticated:
        is_admin_user = (
            request.user.groups.filter(name='Admin').exists()
            or request.user.is_superuser
        )
    else:
        is_admin_user = False

    return {'is_admin_user': is_admin_user}