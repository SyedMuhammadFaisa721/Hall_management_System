import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import complain_box


class ComplaintSubmissionTests(TestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        media_settings.enable()
        self.addCleanup(self.media_directory.cleanup)
        self.addCleanup(media_settings.disable)

    def valid_submission(self, **overrides):
        data = {
            'complainant_type': 'event_guest',
            'customer_name': 'Test Guest',
            'customer_email': 'guest@example.com',
            'user_contact': '03001234567',
            'booking_reference': 'BK-2026-001',
            'happened_closest_match': 'Event Service',
            'subject': 'Service concern',
            'message': 'The scheduled service started late.',
            'message_mode': 'text',
        }
        data.update(overrides)
        return data

    def test_text_submission_is_saved_and_returns_reference(self):
        response = self.client.post(
            reverse('user_complain_interface'),
            self.valid_submission(),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        complaint = complain_box.objects.get()
        self.assertEqual(complaint.message, 'The scheduled service started late.')
        self.assertEqual(complaint.complainant_type, 'event_guest')
        self.assertContains(response, complaint.complain_id)
        self.assertContains(response, 'submitted successfully')
        self.assertContains(response, 'aria-label="Close message"')

    def test_voice_only_submission_is_saved_and_protected(self):
        recording = SimpleUploadedFile(
            'voice-complaint.webm',
            b'test recording data',
            content_type='audio/webm',
        )
        response = self.client.post(
            reverse('user_complain_interface'),
            self.valid_submission(
                message='',
                message_mode='voice',
                voice_complain=recording,
            ),
        )

        self.assertEqual(response.status_code, 302)
        complaint = complain_box.objects.get()
        self.assertTrue(complaint.voice_complain)
        file_url = reverse(
            'complaint_upload',
            args=[complaint.complain_id, 'voice'],
        )

        self.assertEqual(self.client.get(file_url).status_code, 302)

        user = get_user_model().objects.create_user(
            username='complaint-audio-reviewer',
            password='test-password',
        )
        self.client.force_login(user)
        file_response = self.client.get(file_url)

        self.assertEqual(file_response.status_code, 200)
        self.assertEqual(b''.join(file_response.streaming_content), b'test recording data')

    def test_submission_without_text_or_recording_is_rejected(self):
        response = self.client.post(
            reverse('user_complain_interface'),
            self.valid_submission(message=''),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Write at least 10 characters')
        self.assertFalse(complain_box.objects.exists())

    def test_voice_submission_rejects_unsupported_file_extensions(self):
        recording = SimpleUploadedFile(
            'voice-complaint.exe',
            b'not audio',
            content_type='application/octet-stream',
        )
        response = self.client.post(
            reverse('user_complain_interface'),
            self.valid_submission(message='', voice_complain=recording),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'File extension')
        self.assertFalse(complain_box.objects.exists())

    def test_manager_inbox_renders_submitted_complaints(self):
        self.client.post(
            reverse('user_complain_interface'),
            self.valid_submission(),
        )
        complaint = complain_box.objects.get()
        user = get_user_model().objects.create_user(
            username='complaint-inbox-reviewer',
            password='test-password',
        )
        self.client.force_login(user)

        response = self.client.get(reverse('complain_box'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, complaint.complain_id)
        self.assertContains(response, 'Service concern')
        self.assertNotContains(response, 'Air conditioning was not working')

    def test_manager_inbox_previews_image_evidence_from_protected_file_route(self):
        image = SimpleUploadedFile(
            'evidence.png',
            b'fake png data',
            content_type='image/png',
        )
        self.client.post(
            reverse('user_complain_interface'),
            self.valid_submission(evidence=image),
        )
        complaint = complain_box.objects.get()
        user = get_user_model().objects.create_user(
            username='complaint-image-reviewer',
            password='test-password',
        )
        self.client.force_login(user)

        response = self.client.get(reverse('complain_box'))
        image_url = reverse(
            'complaint_upload',
            args=[complaint.complain_id, 'evidence'],
        )

        self.assertContains(response, f'<img class="complaint-evidence-preview" src="{image_url}"')
        image_response = self.client.get(image_url)
        self.assertEqual(image_response.status_code, 200)
        self.assertTrue(image_response['Content-Disposition'].startswith('inline;'))
        self.assertEqual(image_response['Content-Type'], 'image/png')
        self.assertEqual(b''.join(image_response.streaming_content), b'fake png data')

    def test_manager_inbox_search_and_status_filter_use_saved_records(self):
        self.client.post(
            reverse('user_complain_interface'),
            self.valid_submission(subject='Late event service'),
        )
        self.client.post(
            reverse('user_complain_interface'),
            self.valid_submission(
                subject='Invoice mismatch',
                message='The invoice amount is not right.',
            ),
        )
        in_progress_complaint = complain_box.objects.get(subject='Invoice mismatch')
        in_progress_complaint.status = 'In progress'
        in_progress_complaint.save(update_fields=['status'])

        user = get_user_model().objects.create_user(
            username='complaint-search-reviewer',
            password='test-password',
        )
        self.client.force_login(user)
        response = self.client.get(
            reverse('complain_box'),
            {'q': 'service', 'status': 'Open'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['complaint_count'], 2)
        self.assertEqual(response.context['page_obj'].paginator.count, 1)
        self.assertContains(response, 'Late event service')
        self.assertNotContains(response, 'Invoice mismatch')
