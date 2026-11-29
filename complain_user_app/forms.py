from django import forms

from .models import complain_box


class ComplaintSubmissionForm(forms.ModelForm):
    complainant_type = forms.ChoiceField(
        choices=complain_box.COMPLAINANT_TYPE_CHOICES,
        required=True,
    )
    customer_email = forms.EmailField(required=True, max_length=254)
    booking_reference = forms.CharField(required=False, max_length=40)

    class Meta:
        model = complain_box
        fields = (
            'complainant_type',
            'customer_name',
            'customer_email',
            'user_contact',
            'booking_reference',
            'happened_closest_match',
            'happened_date',
            'subject',
            'message',
            'evidence',
            'voice_complain',
        )
        widgets = {
            'happened_date': forms.DateInput(attrs={'type': 'date'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        message = (cleaned_data.get('message') or '').strip()
        voice_recording = cleaned_data.get('voice_complain')

        if not voice_recording and len(message) < 10:
            self.add_error(
                None,
                'Write at least 10 characters or attach a voice recording.',
            )

        cleaned_data['message'] = message
        return cleaned_data
