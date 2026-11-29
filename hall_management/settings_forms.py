from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError

from .models import HallMasterUserPreferences, HallMasterWorkspaceSettings


# START: Settings page backend forms
class HallMasterAccountSettingsForm(forms.Form):
    username = forms.CharField(max_length=150, label='Username')
    profile_name = forms.CharField(max_length=150, label='Full name')
    profile_email = forms.EmailField(max_length=254, required=False, label='Email address')
    phone = forms.CharField(max_length=30, required=False, label='Phone')
    email_notifications = forms.BooleanField(required=False)
    booking_alerts = forms.BooleanField(required=False)
    payment_alerts = forms.BooleanField(required=False)
    reminder_alerts = forms.BooleanField(required=False)
    compact_mode = forms.BooleanField(required=False)
    desktop_sidebar = forms.BooleanField(required=False)
    new_password = forms.CharField(
        required=False,
        strip=False,
        widget=forms.PasswordInput,
        label='New password',
    )
    confirm_password = forms.CharField(
        required=False,
        strip=False,
        widget=forms.PasswordInput,
        label='Confirm new password',
    )

    PREFERENCE_FIELDS = (
        'phone',
        'email_notifications',
        'booking_alerts',
        'payment_alerts',
        'reminder_alerts',
        'compact_mode',
        'desktop_sidebar',
    )

    def __init__(self, *args, user, preferences, **kwargs):
        self.user = user
        self.preferences = preferences
        initial = {
            'username': user.get_username(),
            'profile_name': user.get_full_name() or user.username,
            'profile_email': user.email,
        }
        initial.update({
            field_name: getattr(preferences, field_name)
            for field_name in self.PREFERENCE_FIELDS
        })
        kwargs.setdefault('initial', initial)
        super().__init__(*args, **kwargs)

        for field in self.fields.values():
            field.widget.attrs['class'] = 'input'
        self.fields['new_password'].widget.attrs.update({
            'autocomplete': 'new-password',
            'placeholder': 'Leave blank to keep current password',
            'id': 'new-password',
        })
        self.fields['confirm_password'].widget.attrs.update({
            'autocomplete': 'new-password',
            'placeholder': 'Re-enter your new password',
            'id': 'confirm-password',
        })
        for field_name in self.PREFERENCE_FIELDS[1:]:
            self.fields[field_name].widget.attrs.pop('class', None)
            self.fields[field_name].widget.attrs['class'] = 'switch'

    def clean_profile_email(self):
        email = self.cleaned_data['profile_email'].strip()
        if not email:
            return email
        user_model = get_user_model()
        if user_model.objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise ValidationError('This email address is already associated with another account.')
        return email

    def clean_username(self):
        user_model = get_user_model()
        username = user_model._meta.get_field('username').clean(
            self.cleaned_data['username'],
            self.user,
        )
        if user_model.objects.filter(username__iexact=username).exclude(pk=self.user.pk).exists():
            raise ValidationError('This username is already in use.')
        return username

    def clean(self):
        cleaned_data = super().clean()
        new_password = cleaned_data.get('new_password')
        confirm_password = cleaned_data.get('confirm_password')

        if new_password and new_password != confirm_password:
            self.add_error('confirm_password', 'The passwords do not match.')
        elif confirm_password and not new_password:
            self.add_error('new_password', 'Enter a new password to confirm it.')
        elif new_password:
            try:
                password_validation.validate_password(new_password, self.user)
            except ValidationError as error:
                self.add_error('new_password', error)

        return cleaned_data

    def save(self):
        self.user.username = self.cleaned_data['username']
        full_name = self.cleaned_data['profile_name'].strip().split()
        self.user.first_name = full_name[0] if full_name else ''
        self.user.last_name = ' '.join(full_name[1:])
        self.user.email = self.cleaned_data['profile_email']

        password_changed = bool(self.cleaned_data['new_password'])
        if password_changed:
            self.user.set_password(self.cleaned_data['new_password'])
        self.user.save(update_fields=['username', 'first_name', 'last_name', 'email', 'password'])

        for field_name in self.PREFERENCE_FIELDS:
            setattr(self.preferences, field_name, self.cleaned_data[field_name])
        self.preferences.save()
        return password_changed


class HallMasterWorkspaceSettingsForm(forms.ModelForm):
    class Meta:
        model = HallMasterWorkspaceSettings
        fields = (
            'venue_name',
            'venue_phone',
            'venue_email',
            'venue_capacity',
            'venue_address',
            'venue_city',
            'booking_duration',
            'advance_percent',
            'default_status',
            'cancellation_policy',
            'currency',
            'payment_methods',
            'invoice_prefix',
            'tax_rate',
            'payment_terms',
        )
        widgets = {
            'cancellation_policy': forms.Textarea(attrs={'class': 'textarea'}),
        }

    def __init__(self, *args, can_manage=True, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name, field in self.fields.items():
            if field_name != 'cancellation_policy':
                field.widget.attrs['class'] = (
                    'select' if isinstance(field.widget, forms.Select) else 'input'
                )
            if not can_manage:
                field.disabled = True
# END: Settings page backend forms.
