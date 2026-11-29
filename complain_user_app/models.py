from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone


def validate_evidence_size(uploaded_file):
    if uploaded_file.size > 10 * 1024 * 1024:
        raise ValidationError('Evidence files must be 10 MB or smaller.')


def validate_voice_complain_size(uploaded_file):
    if uploaded_file.size > 20 * 1024 * 1024:
        raise ValidationError('Voice recordings must be 20 MB or smaller.')


class complain_box(models.Model):
    COMPLAINANT_TYPE_CHOICES = [
        ('event_guest', 'Event guest'),
        ('staff', 'Hall staff'),
    ]

    complain_id = models.CharField(max_length=10, primary_key=True, editable=False)

    def save(self, *args, **kwargs):
        if not self.complain_id:
            last_complaint = complain_box.objects.filter(
                complain_id__startswith='COM-'
            ).order_by('-complain_id').first()
            next_number = (
                int(last_complaint.complain_id.split('-')[-1]) + 1
                if last_complaint
                else 1
            )
            self.complain_id = f'COM-{next_number:03d}'
        super().save(*args, **kwargs)

    customer_name = models.CharField(max_length=100)
    customer_email = models.EmailField(blank=True, default='Email Not Provided')
    subject = models.CharField(max_length=120)
    message = models.TextField(blank=True)
    status = models.CharField(max_length=20, default='Open')
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    evidence = models.FileField(
        upload_to='complain_evidence/',
        blank=True,
        null=True,
        validators=[
            FileExtensionValidator(['jpg', 'jpeg', 'png', 'pdf']),
            validate_evidence_size,
        ],
    )
    user_contact = models.CharField(max_length=20, blank=True)
    voice_complain = models.FileField(
        upload_to='voice_complains/',
        blank=True,
        null=True,
        validators=[
            FileExtensionValidator(['m4a', 'mp4', 'mp3', 'ogg', 'wav', 'webm']),
            validate_voice_complain_size,
        ],
    )
    happened_date = models.DateField(blank=True, null=True)
    complainant_type = models.CharField(max_length=20, choices=COMPLAINANT_TYPE_CHOICES, blank=True, default='')
    booking_reference = models.CharField(max_length=40, blank=True, default='')
    happened_closest_match = models.CharField(max_length=100, choices=[
            ('Event Service', 'Event Service'),
            ('Food & Catering', 'Food & Catering'),
            ('Venue & Facilities', 'Venue & Facilities'),
            ('Staff Experience', 'Staff Experience'),
            ('Booking & Billing', 'Booking & Billing'),
            ('Something else', 'Something else'),
            ], default='Something else'
        )

    def __str__(self):
        return self.complain_id

