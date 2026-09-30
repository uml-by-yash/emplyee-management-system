#!/usr/bin/env bash
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate

python manage.py shell -c "
from django.contrib.auth.models import User, Group

Group.objects.get_or_create(name='Admin')
Group.objects.get_or_create(name='Staff')

import os
username = os.environ.get('DJANGO_SUPERUSER_USERNAME')
email = os.environ.get('DJANGO_SUPERUSER_EMAIL')
password = os.environ.get('DJANGO_SUPERUSER_PASSWORD')

if username and not User.objects.filter(username=username).exists():
    user = User.objects.create_superuser(username=username, email=email, password=password)
    admin_group = Group.objects.get(name='Admin')
    user.groups.add(admin_group)
    print(f'Superuser {username} created and added to Admin group.')
else:
    print('Superuser already exists or username not set, skipping.')
"