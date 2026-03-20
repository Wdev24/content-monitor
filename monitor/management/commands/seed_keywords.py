"""
Management command: seed_keywords

Populates the database with the four example keywords from the assignment.
Safe to run multiple times — existing entries are left untouched.

Usage:
    python manage.py seed_keywords
"""

from django.core.management.base import BaseCommand

from monitor.models import Keyword


class Command(BaseCommand):
    help = "Seed the database with the four example keywords from the assignment spec."

    KEYWORDS = ["python", "django", "automation", "data pipeline"]

    def handle(self, *args, **options):
        self.stdout.write(self.style.MIGRATE_HEADING("Seeding keywords..."))
        created = 0

        for name in self.KEYWORDS:
            _, was_created = Keyword.objects.get_or_create(name=name)
            if was_created:
                created += 1
                self.stdout.write(self.style.SUCCESS(f"  ✓  Created : {name}"))
            else:
                self.stdout.write(f"  –  Exists  : {name}")

        self.stdout.write(
            self.style.SUCCESS(f"\nDone. {created}/{len(self.KEYWORDS)} keyword(s) created.")
        )
