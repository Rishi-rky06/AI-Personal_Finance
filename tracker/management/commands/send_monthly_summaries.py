from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from tracker.views import send_monthly_summary


class Command(BaseCommand):
    help = 'Send monthly finance summary emails to all users'

    def handle(self, *args, **kwargs):
        users = User.objects.filter(email__isnull=False).exclude(email='')
        for user in users:
            send_monthly_summary(user)
            self.stdout.write(f'Sent summary to {user.email}')