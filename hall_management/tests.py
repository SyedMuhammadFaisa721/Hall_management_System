import re
from io import BytesIO
from datetime import date, timedelta
from decimal import Decimal
from smtplib import SMTPException
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.test import SimpleTestCase, TestCase
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader
from urllib.parse import urlparse
from axes.models import AccessAttempt

from manage import _is_local_runserver_command
from .models import (
    BookingChangeHistory,
    HallMasterWorkspaceSettings,
    Hall_portion,
    IpLoginLockout,
    Inventory,
    InventoryCategory,
    expense,
    newbooking,
    payment,
    staff,
)
from .views import _build_invoice, _build_invoice_pdf, _percentage_change


class LocalRunserverConfigurationTests(SimpleTestCase):
    def test_only_loopback_runserver_commands_enable_local_mode(self):
        self.assertTrue(_is_local_runserver_command(['manage.py', 'runserver']))
        self.assertTrue(
            _is_local_runserver_command(['manage.py', 'runserver', '127.0.0.1:8000'])
        )
        self.assertFalse(
            _is_local_runserver_command(['manage.py', 'runserver', '0.0.0.0:8000'])
        )
        self.assertFalse(_is_local_runserver_command(['manage.py', 'migrate']))


class LoginAttemptFeedbackTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='login-feedback-user',
            password='correct-password',
        )

    def test_login_page_explains_ip_lockout_policy(self):
        response = self.client.get(reverse('login'))

        self.assertContains(response, 'After 3 incorrect passwords')
        self.assertContains(response, 'Your account itself is not blocked.')

    def test_invalid_credentials_show_generic_error_and_remaining_attempts(self):
        response = self.client.post(
            reverse('login'),
            {'username': self.user.username, 'password': 'wrong-password'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Your username or password is incorrect.')
        self.assertContains(response, '2 login attempts remaining.')
        response_html = response.content.decode()
        self.assertLess(
            response_html.index('Your username or password is incorrect.'),
            response_html.index('User Name'),
        )

        response = self.client.post(
            reverse('login'),
            {'username': self.user.username, 'password': 'wrong-password'},
        )
        self.assertContains(response, '1 login attempt remaining.')

    def test_unknown_username_receives_same_generic_error(self):
        response = self.client.post(
            reverse('login'),
            {'username': 'unknown-login-user', 'password': 'wrong-password'},
        )

        self.assertContains(response, 'Your username or password is incorrect.')
        self.assertContains(response, '2 login attempts remaining.')

    def test_three_incorrect_passwords_block_the_ip_for_thirty_minutes(self):
        for _ in range(3):
            response = self.client.post(
                reverse('login'),
                {'username': self.user.username, 'password': 'wrong-password'},
            )

        self.assertEqual(response.status_code, 403)
        self.assertContains(
            response,
            'Your IP address is blocked for 30 minutes.',
            status_code=403,
        )
        self.assertNotContains(
            response,
            'Your username or password is incorrect.',
            status_code=403,
        )
        self.assertContains(response, 'id="ip-lockout-countdown"', status_code=403)

        lockout = IpLoginLockout.objects.get(ip_address='127.0.0.1')
        self.assertEqual(lockout.block_stage, 1)
        self.assertGreater(
            lockout.blocked_until,
            timezone.now() + timedelta(minutes=29),
        )

    def test_expired_blocks_escalate_to_one_day_then_permanent(self):
        for _ in range(3):
            self.client.post(
                reverse('login'),
                {'username': self.user.username, 'password': 'wrong-password'},
            )

        lockout = IpLoginLockout.objects.get(ip_address='127.0.0.1')
        lockout.blocked_until = timezone.now() - timedelta(seconds=1)
        lockout.save(update_fields=['blocked_until'])

        response = self.client.post(
            reverse('login'),
            {'username': self.user.username, 'password': 'wrong-password'},
        )
        self.assertEqual(response.status_code, 403)
        self.assertContains(
            response,
            'Your IP address is blocked for 1 day due',
            status_code=403,
        )

        lockout.refresh_from_db()
        self.assertEqual(lockout.block_stage, 2)
        self.assertGreater(
            lockout.blocked_until,
            timezone.now() + timedelta(hours=23),
        )

        lockout.blocked_until = timezone.now() - timedelta(seconds=1)
        lockout.save(update_fields=['blocked_until'])
        response = self.client.post(
            reverse('login'),
            {'username': self.user.username, 'password': 'wrong-password'},
        )
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, 'permanently blocked', status_code=403)

        lockout.refresh_from_db()
        self.assertEqual(lockout.block_stage, 3)
        self.assertIsNone(lockout.blocked_until)

    def test_ip_block_does_not_block_the_account_from_another_ip(self):
        for _ in range(3):
            self.client.post(
                reverse('login'),
                {'username': self.user.username, 'password': 'wrong-password'},
            )

        response = self.client.post(
            reverse('login'),
            {
                'username': self.user.username,
                'password': 'correct-password',
            },
            REMOTE_ADDR='192.0.2.44',
        )

        self.assertRedirects(
            response,
            reverse('dashboard'),
            fetch_redirect_response=False,
        )

    def test_correct_login_after_one_day_block_resets_the_ip_cycle(self):
        IpLoginLockout.objects.create(
            ip_address='127.0.0.1',
            block_stage=2,
            blocked_until=timezone.now() - timedelta(seconds=1),
        )

        response = self.client.post(
            reverse('login'),
            {'username': self.user.username, 'password': 'correct-password'},
        )

        self.assertRedirects(
            response,
            reverse('dashboard'),
            fetch_redirect_response=False,
        )
        self.assertFalse(
            IpLoginLockout.objects.filter(ip_address='127.0.0.1').exists(),
        )

        self.client.logout()
        for _ in range(3):
            response = self.client.post(
                reverse('login'),
                {'username': self.user.username, 'password': 'wrong-password'},
            )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            IpLoginLockout.objects.get(ip_address='127.0.0.1').block_stage,
            1,
        )

    def test_locked_ip_cannot_sign_in_even_with_the_correct_password(self):
        for _ in range(3):
            self.client.post(
                reverse('login'),
                {'username': self.user.username, 'password': 'wrong-password'},
            )

        response = self.client.post(
            reverse('login'),
            {'username': self.user.username, 'password': 'correct-password'},
        )

        self.assertEqual(response.status_code, 403)
        self.assertContains(
            response,
            'Your IP address is blocked for 30 minutes.',
            status_code=403,
        )

    def test_valid_credentials_still_sign_in(self):
        response = self.client.post(
            reverse('login'),
            {'username': self.user.username, 'password': 'correct-password'},
        )

        self.assertRedirects(
            response,
            reverse('dashboard'),
            fetch_redirect_response=False,
        )


class BookingFormTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='booking-form-test',
            password='test-password',
        )
        self.client.force_login(self.user)
        self.portion = Hall_portion.objects.create(
            portion_name='A',
            portion_capacity=200,
        )

    def valid_booking_data(self, **overrides):
        data = {
            'customer_name': 'Booking Form Customer',
            'phone_number': '03001234567',
            'nic_number': '12345-1234567-1',
            'customer_email': 'booking@example.com',
            'event_name': 'Wedding Reception',
            'event_type': 'Wedding',
            'event_date': '2026-12-20',
            'event_time': 'Day',
            'event_guest': '120',
            'event_hall': [str(self.portion.pk)],
            'special_req': 'Stage setup',
            'hall_price': '75000',
            'status': 'Confirmed',
            'service': 'Buffet Service',
            'payment_method': 'Bank Transfer',
        }
        data.update(overrides)
        return data

    def create_existing_booking(self, event_date):
        booking = newbooking.objects.create(
            customer_name='Existing Customer',
            phone_number='03001234567',
            nic_number='12345-1234567-9',
            customer_email='existing@example.com',
            event_name='Existing Wedding',
            event_type='Wedding',
            event_date=event_date,
            event_guest=100,
            hall_price=75000,
            status='Confirmed',
            event_time='Day',
            payment_status='Pending',
        )
        booking.event_hall.add(self.portion)
        return booking

    def invoice_url_for(self, booking):
        invoice_id = booking.booking_id.replace('BK-', 'INV-', 1)
        return f"{reverse('invoice_detail', args=[invoice_id])}?popup=1"

    def test_booking_form_renders_payment_methods_from_payment_model(self):
        response = self.client.get(reverse('bookingform'))

        self.assertEqual(response.status_code, 200)
        for value, label in payment._meta.get_field('method').choices:
            self.assertContains(response, f'value="{value}"')
            self.assertContains(response, label)

    def test_booking_form_saves_booking_halls_event_shift_and_payment_method(self):
        with patch('hall_management.views._send_invoice_email') as send_invoice:
            response = self.client.post(
                reverse('bookingform'),
                self.valid_booking_data(),
            )

        booking = newbooking.objects.get(customer_email='booking@example.com')
        send_invoice.assert_called_once()
        self.assertEqual(send_invoice.call_args.args[1], booking)
        self.assertRedirects(
            response,
            self.invoice_url_for(booking),
            fetch_redirect_response=False,
        )
        invoice_response = self.client.get(response.url)
        self.assertEqual(invoice_response.status_code, 200)
        self.assertContains(invoice_response, booking.customer_name)
        self.assertContains(invoice_response, booking.event_name)
        self.assertEqual(booking.event_time, 'Day')
        self.assertEqual(booking.payment_method, 'Bank Transfer')
        self.assertEqual(booking.service, 'Buffet Service')
        self.assertEqual(list(booking.event_hall.all()), [self.portion])
        saved_payment = payment.objects.get(booking=booking)
        self.assertEqual(saved_payment.amount, Decimal('75000.00'))
        self.assertEqual(saved_payment.payment_status, 'Pending')

    def test_booking_form_rejects_same_portion_date_and_event_time(self):
        existing_booking = newbooking.objects.create(
            customer_name='Existing Customer',
            phone_number='03001234567',
            nic_number='12345-1234567-9',
            customer_email='existing@example.com',
            event_name='Existing Wedding',
            event_type='Wedding',
            event_date=date(2026, 12, 20),
            event_guest=100,
            hall_price=75000,
            status='Confirmed',
            event_time='Day',
            payment_status='Pending',
        )
        existing_booking.event_hall.add(self.portion)

        response = self.client.post(
            reverse('bookingform'),
            self.valid_booking_data(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'already have a booking')
        self.assertContains(response, 'View availability calendar for this date')
        self.assertContains(response, '?date=2026-12-20#availability-calendar')
        self.assertEqual(newbooking.objects.count(), 1)

    def test_booking_form_allows_same_date_and_time_for_different_portion(self):
        other_portion = Hall_portion.objects.create(
            portion_name='B',
            portion_capacity=200,
        )
        existing_booking = newbooking.objects.create(
            customer_name='Existing Customer',
            phone_number='03001234567',
            nic_number='12345-1234567-9',
            customer_email='existing@example.com',
            event_name='Existing Wedding',
            event_type='Wedding',
            event_date=date(2026, 12, 20),
            event_guest=100,
            hall_price=75000,
            status='Confirmed',
            event_time='Day',
            payment_status='Pending',
        )
        existing_booking.event_hall.add(self.portion)

        response = self.client.post(
            reverse('bookingform'),
            self.valid_booking_data(event_hall=[str(other_portion.pk)]),
        )

        booking = newbooking.objects.get(customer_email='booking@example.com')
        self.assertRedirects(
            response,
            self.invoice_url_for(booking),
            fetch_redirect_response=False,
        )
        self.assertEqual(newbooking.objects.count(), 2)

    def test_booking_form_rejects_past_event_date(self):
        with patch('hall_management.form.timezone.localdate', return_value=date(2026, 12, 21)):
            response = self.client.post(
                reverse('bookingform'),
                self.valid_booking_data(event_date='2026-12-20'),
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Past dates cannot be booked.')
        self.assertEqual(newbooking.objects.count(), 0)

    def test_booking_form_date_picker_starts_at_today(self):
        with patch('hall_management.views.timezone.localdate', return_value=date(2026, 12, 21)):
            response = self.client.get(reverse('bookingform'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'min="2026-12-21"')

    def test_advance_booking_saves_amount_within_hall_price(self):
        response = self.client.post(
            reverse('bookingform'),
            self.valid_booking_data(status='Advance', advance_amount='25000'),
        )

        booking = newbooking.objects.get(customer_email='booking@example.com')
        self.assertRedirects(
            response,
            self.invoice_url_for(booking),
            fetch_redirect_response=False,
        )
        self.assertEqual(booking.advance_amount, 25000)
        saved_payment = payment.objects.get(booking=booking)
        self.assertEqual(saved_payment.method, 'Bank Transfer')
        self.assertEqual(saved_payment.amount, Decimal('75000.00'))
        self.assertEqual(saved_payment.refference_num, 'None')
        self.assertEqual(saved_payment.payment_status, 'Advance')
        self.assertEqual(saved_payment.remaining_amount, Decimal('50000.00'))

    def test_advance_amount_greater_than_hall_price_is_rejected(self):
        response = self.client.post(
            reverse('bookingform'),
            self.valid_booking_data(status='Advance', advance_amount='75001'),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Advance amount cannot exceed hall price.')
        self.assertEqual(newbooking.objects.count(), 0)

    def test_advance_status_requires_an_amount(self):
        response = self.client.post(
            reverse('bookingform'),
            self.valid_booking_data(status='Advance'),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Enter the advance amount.')
        self.assertEqual(newbooking.objects.count(), 0)

    def test_invalid_booking_form_renders_errors_without_creating_booking(self):
        response = self.client.post(reverse('bookingform'), {'customer_name': ''})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'This field is required.')
        self.assertEqual(newbooking.objects.count(), 0)

    def test_edit_booking_prefills_and_updates_booking_and_placeholder_payment(self):
        event_date = date.today() + timedelta(days=30)
        booking = self.create_existing_booking(event_date)
        original_booking_id = booking.booking_id
        original_created_at = booking.created_at
        placeholder = payment.objects.create(
            booking=booking,
            method='cash',
            amount=Decimal('75000.00'),
            refference_num='None',
            payment_status='Pending',
        )
        recorded_payment = payment.objects.create(
            booking=booking,
            method='cash',
            amount=Decimal('5000.00'),
            refference_num='TXN-123',
            payment_status='Paid',
        )
        other_portion = Hall_portion.objects.create(
            portion_name='B',
            portion_capacity=200,
        )

        get_response = self.client.get(
            reverse('edit_booking', args=[booking.booking_id])
        )

        self.assertEqual(get_response.status_code, 200)
        self.assertContains(get_response, f'value="{booking.nic_number}"')
        self.assertIn(str(self.portion.pk), get_response.context['selected_hall_ids'])

        response = self.client.post(
            reverse('edit_booking', args=[booking.booking_id]),
            self.valid_booking_data(
                customer_name='Updated Customer',
                nic_number='12345-1234567-1',
                event_date=event_date.isoformat(),
                event_hall=[str(other_portion.pk)],
                hall_price='80000',
                status='Advance',
                advance_amount='12000',
                payment_method='Bank Transfer',
            ),
        )

        self.assertRedirects(response, reverse('bookings'), fetch_redirect_response=False)
        message_response = self.client.get(reverse('settings'))
        self.assertContains(message_response, 'Booking Updated Successfully')
        booking.refresh_from_db()
        placeholder.refresh_from_db()
        recorded_payment.refresh_from_db()
        self.assertEqual(booking.booking_id, original_booking_id)
        self.assertEqual(booking.created_at, original_created_at)
        self.assertEqual(booking.customer_name, 'Updated Customer')
        self.assertEqual(booking.advance_amount, 12000)
        self.assertEqual(list(booking.event_hall.all()), [other_portion])
        self.assertEqual(placeholder.amount, Decimal('80000.00'))
        self.assertEqual(placeholder.method, 'Bank Transfer')
        self.assertEqual(placeholder.payment_status, 'Advance')
        self.assertEqual(recorded_payment.amount, Decimal('5000.00'))
        self.assertEqual(recorded_payment.refference_num, 'TXN-123')
        self.assertEqual(recorded_payment.payment_status, 'Paid')

    def test_edit_booking_shows_availability_link_for_conflicts(self):
        event_date = date.today() + timedelta(days=30)
        booking = self.create_existing_booking(event_date)
        self.create_existing_booking(event_date)

        response = self.client.post(
            reverse('edit_booking', args=[booking.booking_id]),
            self.valid_booking_data(
                customer_name='Should Not Be Saved',
                event_date=event_date.isoformat(),
                event_hall=[str(self.portion.pk)],
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'already have a booking')
        self.assertContains(
            response,
            f'?date={event_date.isoformat()}#availability-calendar',
        )
        self.assertContains(response, 'value="12345-1234567-1"')
        booking.refresh_from_db()
        self.assertEqual(booking.customer_name, 'Existing Customer')

    def test_edit_booking_allows_unchanged_past_event_date(self):
        event_date = date(2020, 1, 1)
        booking = self.create_existing_booking(event_date)
        post_data = self.valid_booking_data(
            customer_name='Updated Past Booking',
            event_date=event_date.isoformat(),
        )

        with (
            patch('hall_management.form.timezone.localdate', return_value=date(2026, 12, 21)),
            patch('hall_management.views.timezone.localdate', return_value=date(2026, 12, 21)),
        ):
            response = self.client.post(
                reverse('edit_booking', args=[booking.booking_id]),
                post_data,
            )

        self.assertRedirects(response, reverse('bookings'), fetch_redirect_response=False)
        booking.refresh_from_db()
        self.assertEqual(booking.customer_name, 'Updated Past Booking')
        self.assertEqual(booking.event_date, event_date)

    def test_view_booking_displays_booking_data_and_selected_halls(self):
        booking = self.create_existing_booking(date.today() + timedelta(days=30))

        response = self.client.get(
            reverse('view_booking', args=[booking.booking_id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, booking.customer_name)
        self.assertContains(response, booking.event_name)
        self.assertContains(response, booking.booking_id)
        self.assertIn(str(self.portion.pk), response.context['selected_hall_ids'])
        self.assertEqual(response.context['form'].instance, booking)

    def test_booking_change_history_counts_edits_and_identifies_owner_and_manager(self):
        event_date = date.today() + timedelta(days=30)
        changed_event_date = event_date + timedelta(days=1)
        booking = self.create_existing_booking(event_date)
        other_portion = Hall_portion.objects.create(
            portion_name='B',
            portion_capacity=200,
        )
        owner_group, _ = Group.objects.get_or_create(name='Hall Owner')
        manager_group, _ = Group.objects.get_or_create(name='Manager')
        user_model = get_user_model()
        owner = user_model.objects.create_user(
            username='history-owner',
            first_name='Hall',
            last_name='Owner',
            password='test-password',
        )
        owner.groups.add(owner_group)
        manager = user_model.objects.create_user(
            username='history-manager',
            first_name='Venue',
            last_name='Manager',
            password='test-password',
        )
        manager.groups.add(manager_group)

        self.client.force_login(owner)
        response = self.client.post(
            reverse('edit_booking', args=[booking.booking_id]),
            self.valid_booking_data(
                customer_name='Owner Updated',
                event_date=changed_event_date.isoformat(),
                event_hall=[str(other_portion.pk)],
            ),
        )
        self.assertRedirects(
            response,
            reverse('bookings'),
            fetch_redirect_response=False,
        )

        self.client.force_login(manager)
        manager_data = self.valid_booking_data(
            customer_name='Owner Updated',
            event_name='Manager Updated',
            event_date=changed_event_date.isoformat(),
            event_hall=[str(other_portion.pk)],
        )
        response = self.client.post(
            reverse('edit_booking', args=[booking.booking_id]),
            manager_data,
        )
        self.assertRedirects(
            response,
            reverse('bookings'),
            fetch_redirect_response=False,
        )

        history = list(
            BookingChangeHistory.objects.filter(booking=booking).order_by('changed_at'),
        )
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0].actor_role, 'Owner')
        self.assertEqual(history[0].actor_name, 'Hall Owner')
        self.assertEqual(history[1].actor_role, 'Manager')
        self.assertEqual(history[1].actor_name, 'Venue Manager')
        self.assertIn(
            {
                'field': 'Event hall',
                'old': ['A'],
                'new': ['B'],
            },
            history[0].changes,
        )
        self.assertIn(
            {
                'field': 'Event date',
                'old': event_date.isoformat(),
                'new': changed_event_date.isoformat(),
            },
            history[0].changes,
        )
        self.assertIn(
            {
                'field': 'Event name',
                'old': 'Wedding Reception',
                'new': 'Manager Updated',
            },
            history[1].changes,
        )

        response = self.client.get(
            reverse('booking_change_history', args=[booking.booking_id]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Changed by Owner')
        self.assertContains(response, 'Changed by Manager')
        self.assertContains(response, 'Manager Updated')

        response = self.client.get(
            reverse('view_booking', args=[booking.booking_id]),
        )
        self.assertEqual(response.context['change_count'], 2)
        self.assertContains(response, '2 changes')
        self.assertContains(
            response,
            reverse('booking_change_history', args=[booking.booking_id]),
        )

        response = self.client.post(
            reverse('edit_booking', args=[booking.booking_id]),
            manager_data,
        )
        self.assertRedirects(
            response,
            reverse('bookings'),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            BookingChangeHistory.objects.filter(booking=booking).count(),
            2,
        )

    def test_booking_hall_history_formats_legacy_array_values_as_portions(self):
        booking = self.create_existing_booking(date.today() + timedelta(days=30))
        BookingChangeHistory.objects.create(
            booking=booking,
            changed_by=self.user,
            actor_name=self.user.username,
            actor_role='Owner',
            changes=[{
                'field': 'Event hall',
                'old': "['A', 'D']",
                'new': "['C', 'D']",
            }],
        )

        response = self.client.get(
            reverse('booking_change_history', args=[booking.booking_id]),
        )

        self.assertEqual(response.status_code, 200)
        for portion in ('Hall A', 'Hall D', 'Hall C'):
            self.assertContains(response, portion)
        self.assertNotContains(response, "['A', 'D']")


class BookingSearchTests(TestCase):
    def test_booking_search_matches_payment_status(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username='booking-search-test',
            password='test-password',
        )
        self.client.force_login(user)
        today = date.today()
        current_date = today.replace(day=15)
        previous_month_end = today.replace(day=1) - timedelta(days=1)
        previous_date = previous_month_end.replace(day=15)
        portion = Hall_portion.objects.create(portion_name='A', portion_capacity=100)

        def create_booking(event_date, status, customer_name):
            return newbooking.objects.create(
                customer_name=customer_name,
                phone_number='03001234567',
                nic_number=f'NIC-{customer_name}',
                customer_email=f'{customer_name.replace(" ", "").lower()}@example.com',
                event_name='Search Test Event',
                event_type='Wedding',
                event_date=event_date,
                event_guest=50,
                hall_price=50000,
                status=status,
                event_time='Day',
                payment_status='Pending',
            )

        create_booking(previous_date, 'Confirmed', 'Previous Confirmed')
        create_booking(previous_date, 'Pending', 'Previous Pending')
        create_booking(previous_date, 'cancelled', 'Previous Cancelled')
        target = create_booking(current_date, 'Confirmed', 'Payment Status Match')
        target.payment_status = 'Advance'
        target.save(update_fields=['payment_status'])
        target.event_hall.add(portion)

        response = self.client.get(reverse('bookings'), {'search': 'Advance'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context['page_obj'].object_list), [target])


class BookingPaginationTests(TestCase):
    def test_booking_tables_use_independent_pagination(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username='booking-pagination-test',
            password='test-password',
        )
        self.client.force_login(user)
        today = date.today()
        previous_month_date = (today.replace(day=1) - timedelta(days=1)).replace(day=15)

        def create_booking(index, event_date, status):
            return newbooking.objects.create(
                customer_name=f'Paginator Customer {index}',
                phone_number=f'0300{index:07d}',
                nic_number=f'PAG-{index:04d}',
                customer_email=f'paginator-{index}@example.com',
                event_name='Paginator Event',
                event_type='Wedding',
                event_date=event_date,
                event_guest=50,
                hall_price=1000,
                status=status,
                event_time='Day',
                payment_status='Pending',
            )

        for index, status in enumerate(('Confirmed', 'Pending', 'cancelled'), start=1):
            booking = create_booking(index, previous_month_date, status)
            newbooking.objects.filter(pk=booking.pk).update(created_at=previous_month_date)
        for index in range(4, 16):
            create_booking(index, today, 'Pending')

        all_bookings_page = self.client.get(reverse('bookings'), {'page': 2})
        self.assertEqual(all_bookings_page.status_code, 200)
        self.assertEqual(all_bookings_page.context['page_obj'].number, 2)
        self.assertEqual(all_bookings_page.context['today_page_obj'].number, 1)

        today_bookings_page = self.client.get(
            reverse('bookings'),
            {'page': 2, 'today_page': 2},
        )
        self.assertEqual(today_bookings_page.status_code, 200)
        self.assertEqual(today_bookings_page.context['page_obj'].number, 2)
        self.assertEqual(today_bookings_page.context['today_page_obj'].number, 2)


class AvailabilityEventsTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='calendar-test',
            password='test-password',
        )
        self.portion = Hall_portion.objects.create(
            portion_name='A',
            portion_capacity=100,
        )
        self.booking = newbooking.objects.create(
            customer_name='Test Customer',
            phone_number='03001234567',
            nic_number='12345-1234567-1',
            customer_email='customer@example.com',
            event_name='Test Wedding',
            event_type='Wedding',
            event_date=date(2026, 11, 9),
            event_guest=80,
            hall_price=50000,
            status='confirmed',
            event_time='Night',
            payment_status='Pending',
        )
        self.booking.event_hall.add(self.portion)

    def test_availability_page_uses_database_portions_and_event_endpoint(self):
        self.client.force_login(self.user)

        with patch('hall_management.views.timezone.localdate', return_value=date(2026, 11, 9)):
            response = self.client.get(reverse('availability'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-events-url="/availability/events/"')
        self.assertContains(response, 'id="availability-portions-data"')
        self.assertContains(response, '"portion_name": "A"')

    def test_available_dates_count_future_dates_with_an_unbooked_active_portion(self):
        self.client.force_login(self.user)
        second_portion = Hall_portion.objects.create(
            portion_name='B',
            portion_capacity=100,
        )
        fully_booked_date = newbooking.objects.create(
            customer_name='Second Customer',
            phone_number='03001234568',
            nic_number='12345-1234567-2',
            customer_email='second@example.com',
            event_name='Second Wedding',
            event_type='Wedding',
            event_date=date(2026, 11, 9),
            event_guest=80,
            hall_price=50000,
            status='confirmed',
            event_time='Night',
            payment_status='Pending',
        )
        fully_booked_date.event_hall.add(second_portion)

        with patch('hall_management.views.timezone.localdate', return_value=date(2026, 11, 9)):
            response = self.client.get(reverse('availability'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['available_dates'], 21)

    def test_calendar_events_include_booking_and_portion_details(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse('availability_events'),
            {'start': '2026-11-01', 'end': '2026-12-01'},
        )

        self.assertEqual(response.status_code, 200)
        event = response.json()['events'][0]
        self.assertEqual(event['start'], '2026-11-09')
        self.assertEqual(event['title'], 'Test Wedding')
        self.assertEqual(event['extendedProps']['customerName'], 'Test Customer')
        self.assertEqual(event['extendedProps']['guestCount'], 80)
        self.assertEqual(event['extendedProps']['halls'], [
            {'id': self.portion.pk, 'name': 'A'},
        ])

    def test_calendar_events_reject_invalid_date_ranges(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse('availability_events'),
            {'start': 'not-a-date', 'end': '2026-12-01'},
        )

        self.assertEqual(response.status_code, 400)


class ReportsViewTests(TestCase):
    def test_booking_history_page_renders_thirty_live_data_rows(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username='booking-history-test',
            password='test-password',
        )
        self.client.force_login(user)

        response = self.client.get(reverse('booking_history'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page'], 'booking-history')
        self.assertContains(response, 'Annual booking history')
        self.assertNotContains(response, 'Sample data')
        self.assertContains(response, 'data-history-year=', count=30)
        self.assertEqual(response.content.count(b'data-history-year='), 30)
        self.assertContains(response, '30 years')

    def test_reports_page_handles_portion_name_filters(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username='reports-test',
            password='test-password',
        )
        self.client.force_login(user)

        response = self.client.get(reverse('reports'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['portion_a'], 0)

    def test_reports_hall_metrics_use_exact_portion_combinations(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username='reports-combination-test',
            password='test-password',
        )
        self.client.force_login(user)
        portion_a = Hall_portion.objects.create(portion_name='A', portion_capacity=100)
        portion_b = Hall_portion.objects.create(portion_name='B', portion_capacity=100)

        previous_booking = newbooking.objects.create(
            customer_name='Previous Customer',
            phone_number='03001234567',
            nic_number='12345-1234567-3',
            customer_email='previous@example.com',
            event_name='Previous Event',
            event_type='Wedding',
            event_date=date(2026, 10, 15),
            event_guest=50,
            hall_price=10000,
            status='Confirmed',
            event_time='Day',
        )
        previous_booking.event_hall.add(portion_a)
        current_booking = newbooking.objects.create(
            customer_name='Current Customer',
            phone_number='03001234568',
            nic_number='12345-1234567-4',
            customer_email='current@example.com',
            event_name='Current Event',
            event_type='Wedding',
            event_date=date(2026, 11, 15),
            event_guest=80,
            hall_price=50000,
            status='Confirmed',
            event_time='Night',
        )
        current_booking.event_hall.add(portion_a, portion_b)

        with patch('hall_management.views.timezone.localdate', return_value=date(2026, 11, 18)):
            response = self.client.get(reverse('reports'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['portion_a'], 0)
        self.assertEqual(response.context['portion_A_b'], 1)
        self.assertEqual(response.context['portion_A_b_display'], '50,000')
        self.assertEqual(response.context['overall_occupancy'], 2)
        self.assertEqual(response.context['portion_A_b_occupancy'], 2)
        self.assertEqual(response.context['portion_a_occupancy'], 0)


class ZeroPreviousMonthMetricTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username='zero-previous-month-test',
            password='test-password',
        )
        self.client.force_login(user)

    def test_percentage_change_handles_zero_previous_values(self):
        self.assertEqual(_percentage_change(0, 0), 0)
        self.assertEqual(_percentage_change(12, 0), 100)
        self.assertEqual(_percentage_change(0, 12), -100)

    def test_metric_pages_render_when_previous_month_has_no_data(self):
        expected_metrics = {
            'dashboard': ('total_booking_percentage', 'total_revenue_percentage'),
            'bookings': (
                'total_booking_percentage',
                'percentage',
                'pending_booking_percentage',
                'booking_cancelled_percentage',
            ),
            'payments': ('monthly_colloection_in_precentage',),
            'expenses': ('monthly_expenses_per',),
            'reports': (
                'booking_count_percentage',
                'total_revenue_percentage',
                'current_month_expense_percentage',
            ),
        }
        with patch(
            'hall_management.views.timezone.localdate',
            return_value=date(2026, 1, 15),
        ):
            for page, metric_keys in expected_metrics.items():
                with self.subTest(page=page):
                    response = self.client.get(reverse(page))
                    self.assertEqual(response.status_code, 200)
                    for metric_key in metric_keys:
                        self.assertEqual(response.context[metric_key], 0)

    def test_metric_pages_handle_current_values_with_zero_previous_month(self):
        current_month = date(2026, 1, 15)
        booking = newbooking.objects.create(
            customer_name='Current Month Customer',
            phone_number='03001234567',
            customer_email='current-month@example.com',
            event_name='Current Month Event',
            event_type='Wedding',
            event_date=current_month,
            event_guest=50,
            hall_price=1000,
            status='Confirmed',
            event_time='Day',
        )
        newbooking.objects.filter(pk=booking.pk).update(created_at=current_month)
        payment.objects.create(
            booking=booking,
            payment_date=current_month,
            method='cash',
            amount=Decimal('250.00'),
            refference_num='CURRENT-MONTH-PAYMENT',
            payment_status='Paid',
        )
        expense.objects.create(
            expense_title='Current month expense',
            expense_category='Electricity',
            date=current_month,
            amount=500,
            paid_by='Test user',
            status='Paid',
        )

        with patch(
            'hall_management.views.timezone.localdate',
            return_value=current_month,
        ):
            expected_metrics = {
                'dashboard': ('total_booking_percentage', 'total_revenue_percentage'),
                'bookings': ('total_booking_percentage', 'percentage'),
                'payments': ('monthly_colloection_in_precentage',),
                'expenses': ('monthly_expenses_per',),
                'reports': (
                    'booking_count_percentage',
                    'total_revenue_percentage',
                    'current_month_expense_percentage',
                ),
            }
            for page, metric_keys in expected_metrics.items():
                with self.subTest(page=page):
                    response = self.client.get(reverse(page))
                    self.assertEqual(response.status_code, 200)
                    for metric_key in metric_keys:
                        self.assertEqual(response.context[metric_key], 100)


class DashboardAvailabilityTests(TestCase):
    def test_dashboard_hall_availability_uses_current_month_bookings(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username='dashboard-availability-test',
            password='test-password',
        )
        self.client.force_login(user)
        portion_a = Hall_portion.objects.create(portion_name='A', portion_capacity=100)
        portion_b = Hall_portion.objects.create(portion_name='B', portion_capacity=100)
        today = date.today()

        confirmed_booking = newbooking.objects.create(
            customer_name='Confirmed Dashboard Customer',
            phone_number='03001234567',
            nic_number='12345-1234567-5',
            customer_email='confirmed-dashboard@example.com',
            event_name='Confirmed Dashboard Event',
            event_type='Wedding',
            event_date=today,
            event_guest=50,
            hall_price=0,
            status='Confirmed',
            event_time='Day',
        )
        confirmed_booking.event_hall.add(portion_a)
        pending_booking = newbooking.objects.create(
            customer_name='Pending Dashboard Customer',
            phone_number='03001234568',
            nic_number='12345-1234567-6',
            customer_email='pending-dashboard@example.com',
            event_name='Pending Dashboard Event',
            event_type='Wedding',
            event_date=today,
            event_guest=50,
            hall_price=0,
            status='Pending',
            event_time='Night',
        )
        pending_booking.event_hall.add(portion_b)

        response = self.client.get(reverse('dashboard'))
        remaining_days = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
        remaining_days = (remaining_days - today).days

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['dashboard_confirmed_bookings'], 1)
        self.assertEqual(response.context['dashboard_pending_bookings'], 1)
        self.assertEqual(response.context['booked_capacity_percentage'], round(100 / remaining_days))
        self.assertEqual(response.context['available_dates'], max(remaining_days - 1, 0))


class InventoryCategoryFormTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='category-test',
            password='test-password',
        )
        self.client.force_login(self.user)

    def test_category_form_saves_category_and_returns_to_form(self):
        response = self.client.post(
            reverse('inventorycategoryform'),
            {'category_name': 'Seating'},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(reverse('inventorycategoryform'), 302)])
        self.assertContains(response, 'Inventory category created successfully.')
        self.assertNotContains(response, 'Frontend preview only')
        self.assertTrue(InventoryCategory.objects.filter(category_name='Seating').exists())

    def test_category_form_displays_validation_errors_without_saving(self):
        response = self.client.post(
            reverse('inventorycategoryform'),
            {'category_name': 'This category name is too long'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ensure this value has at most 20 characters')
        self.assertEqual(InventoryCategory.objects.count(), 0)


class ExpenseFormTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='expense-test',
            password='test-password',
        )
        self.client.force_login(self.user)

    def test_expense_form_saves_and_confirms_creation(self):
        response = self.client.post(
            reverse('expensesform'),
            {
                'expense_title': 'Generator fuel',
                'expense_category': 'Electricity',
                'date': '2026-11-14',
                'amount': '2500',
                'paid_by': 'Hall manager',
                'status': 'Pending',
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(reverse('expensesform'), 302)])
        self.assertContains(response, 'Expense created successfully.')
        saved_expense = expense.objects.get(expense_title='Generator fuel')
        self.assertEqual(saved_expense.expense_category, 'Electricity')
        self.assertEqual(saved_expense.amount, 2500)
        self.assertEqual(saved_expense.status, 'Pending')

    def test_expense_form_rejects_invalid_category_and_nonpositive_amount(self):
        response = self.client.post(
            reverse('expensesform'),
            {
                'expense_title': 'Water bill',
                'expense_category': 'Invalid category',
                'date': '2026-11-14',
                'amount': '0',
                'paid_by': 'Hall manager',
                'status': 'Paid',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Select a valid choice')
        self.assertContains(response, 'Ensure this value is greater than or equal to 1.')
        self.assertContains(response, 'value="Water bill"')
        self.assertEqual(expense.objects.count(), 0)


class PaymentFormTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='payment-test',
            password='test-password',
        )
        self.client.force_login(self.user)
        self.booking = newbooking.objects.create(
            customer_name='Payment Customer',
            phone_number='03001234567',
            nic_number='12345-1234567-1',
            customer_email='payment@example.com',
            event_name='Wedding',
            event_type='Wedding',
            event_date=date(2026, 12, 20),
            event_guest=100,
            hall_price=100000,
            status='confirmed',
            event_time='Night',
            payment_status='Pending',
        )

    def test_payment_form_lists_bookings_and_default_payment_date(self):
        response = self.client.get(reverse('paymentform'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.booking.booking_id)
        self.assertContains(response, 'type="date"')
        self.assertContains(response, 'name="csrfmiddlewaretoken"')

    def test_payment_form_saves_payment_and_redirects_to_ledger(self):
        response = self.client.post(
            reverse('paymentform'),
            {
                'booking': self.booking.booking_id,
                'payment_date': '2026-11-14',
                'method': 'Bank Transfer',
                'amount': '25000.50',
                'refference_num': 'BANK-REF-001',
                'payment_status': 'advance',
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(reverse('payments'), 302)])
        self.assertContains(response, 'Payment recorded successfully.')
        saved_payment = payment.objects.get(refference_num='BANK-REF-001')
        self.assertEqual(saved_payment.booking, self.booking)
        self.assertEqual(saved_payment.amount, 25000.50)
        self.assertTrue(saved_payment.payment_id)

    def test_payment_form_shows_selected_booking_details(self):
        response = self.client.get(reverse('paymentform'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'BOOKING SUMMARY')
        self.assertContains(response, 'Payment Customer')
        self.assertContains(response, 'event_type_status')
        self.assertContains(response, 'remaining_balance')

    def test_payment_form_rejects_amount_above_balance_after_advance_and_payments(self):
        self.booking.advance_amount = 20000
        self.booking.save(update_fields=['advance_amount'])
        payment.objects.create(
            booking=self.booking,
            method='cash',
            amount=Decimal('30000.00'),
            refference_num='EXISTING-001',
            payment_status='paid',
        )

        response = self.client.post(
            reverse('paymentform'),
            {
                'booking': self.booking.booking_id,
                'payment_date': '2026-11-14',
                'method': 'cash',
                'amount': '50000.01',
                'refference_num': 'OVER-BALANCE',
                'payment_status': 'paid',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Amount cannot exceed the remaining balance of PKR 50,000.00.')
        self.assertFalse(payment.objects.filter(refference_num='OVER-BALANCE').exists())

    def test_payment_form_balance_ignores_booking_total_placeholder_payment(self):
        self.booking.advance_amount = 20000
        self.booking.save(update_fields=['advance_amount'])
        payment.objects.create(
            booking=self.booking,
            method='cash',
            amount=Decimal('100000.00'),
            refference_num='None',
            payment_status='Advance',
        )

        response = self.client.post(
            reverse('paymentform'),
            {
                'booking': self.booking.booking_id,
                'payment_date': '2026-11-14',
                'method': 'cash',
                'amount': '80000',
                'refference_num': 'REMAINING-BALANCE',
                'payment_status': 'paid',
            },
        )

        self.assertRedirects(response, reverse('payments'), fetch_redirect_response=False)
        saved_payment = payment.objects.get(refference_num='REMAINING-BALANCE')
        self.assertEqual(saved_payment.amount, Decimal('80000.00'))

    def test_payment_form_rejects_nonpositive_amount_and_invalid_method(self):
        response = self.client.post(
            reverse('paymentform'),
            {
                'booking': self.booking.booking_id,
                'payment_date': '2026-11-14',
                'method': 'Unknown',
                'amount': '0',
                'refference_num': 'INVALID-REF',
                'payment_status': 'advance',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ensure this value is greater than or equal to 0.01.')
        self.assertContains(response, 'Select a valid choice')
        self.assertEqual(payment.objects.count(), 0)

    def test_payments_page_renders_remaining_amount_without_template_arithmetic(self):
        self.booking.advance_amount = 20000
        self.booking.save(update_fields=['advance_amount'])
        payment.objects.create(
            booking=self.booking,
            payment_date=date(2026, 11, 14),
            method='cash',
            amount=Decimal('25000.00'),
            refference_num='REMAINING-001',
            payment_status='advance',
        )

        response = self.client.get(reverse('payments'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page_obj'][0].remaining_amount, Decimal('5000.00'))


class InventoryFormTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='inventory-test',
            password='test-password',
        )
        self.client.force_login(self.user)
        self.category = InventoryCategory.objects.create(category_name='Seating')

    def test_inventory_form_saves_and_redirects_to_inventory_list(self):
        response = self.client.post(
            reverse('inventoryform'),
            {
                'inventory_name': 'Banquet chair',
                'category': str(self.category.pk),
                'inventory_quantity': '10',
                'available_quantity': '10',
                'damage_quantity': '0',
            },
        )

        self.assertRedirects(response, reverse('inventory'))
        item = Inventory.objects.get(inventory_name='Banquet chair')
        self.assertEqual(item.category, self.category)
        self.assertEqual(item.damage_quantity, 0)

    def test_inventory_form_shows_invalid_quantity_error_on_damaged_field(self):
        response = self.client.post(
            reverse('inventoryform'),
            {
                'inventory_name': 'Banquet chair',
                'category': str(self.category.pk),
                'inventory_quantity': '10',
                'available_quantity': '8',
                'damage_quantity': '3',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Available and damaged quantities cannot exceed total quantity.')
        self.assertContains(response, 'id="inventory-damaged-errors"')
        self.assertContains(response, 'value="8"')
        self.assertContains(response, f'<option value="{self.category.pk}" selected>')
        self.assertEqual(Inventory.objects.count(), 0)

    def test_inventory_form_shows_invalid_category_error_on_category_field(self):
        response = self.client.post(
            reverse('inventoryform'),
            {
                'inventory_name': 'Banquet chair',
                'category': 'not-a-category-id',
                'inventory_quantity': '10',
                'available_quantity': '8',
                'damage_quantity': '2',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="inventory-category-errors"')
        self.assertContains(response, 'Select a valid choice')
        self.assertEqual(Inventory.objects.count(), 0)

    def test_inventory_form_shows_negative_quantity_errors_on_each_quantity_field(self):
        response = self.client.post(
            reverse('inventoryform'),
            {
                'inventory_name': 'Banquet chair',
                'category': str(self.category.pk),
                'inventory_quantity': '-1',
                'available_quantity': '-2',
                'damage_quantity': '-3',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="inventory-total-errors"')
        self.assertContains(response, 'id="inventory-available-errors"')
        self.assertContains(response, 'id="inventory-damaged-errors"')
        self.assertContains(response, 'Quantity cannot be negative.')
        self.assertEqual(Inventory.objects.count(), 0)


class RecordEditViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='record-edit-test',
            password='test-password',
        )
        self.client.force_login(self.user)
        self.category = InventoryCategory.objects.create(category_name='Seating')
        self.expense_obj = expense.objects.create(
            expense_title='Generator fuel',
            expense_category='Electricity',
            date=date(2026, 11, 14),
            amount=2500,
            paid_by='Hall manager',
            status='Paid',
        )
        self.inventory_obj = Inventory.objects.create(
            inventory_name='Banquet chair',
            category=self.category,
            inventory_quantity=10,
            available_quantity=8,
            damage_quantity=2,
        )
        self.staff_obj = staff.objects.create(
            staff_name='Nina Khan',
            staff_email='nina@example.com',
            staff_number='03001234567',
            staff_role='Accountant',
            staff_nic_num='12345-1234567-1',
            staff_status='Active',
            staff_join_date=date(2026, 1, 2),
            category='Finance',
            Salary_status='Paid',
        )

    def test_expense_edit_prefills_updates_and_view_shows_saved_data(self):
        response = self.client.get(
            reverse('edit_expense', args=[self.expense_obj.expense_id]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="2026-11-14"')
        self.assertContains(response, 'value="Generator fuel"')

        response = self.client.post(
            reverse('edit_expense', args=[self.expense_obj.expense_id]),
            {
                'expense_title': 'Updated generator fuel',
                'expense_category': 'Maintenance',
                'date': '2026-11-15',
                'amount': '3000',
                'paid_by': 'Nina Khan',
                'status': 'Pending',
            },
        )

        self.assertRedirects(
            response,
            reverse('expenses'),
            fetch_redirect_response=False,
        )
        self.expense_obj.refresh_from_db()
        self.assertEqual(self.expense_obj.expense_title, 'Updated generator fuel')
        self.assertEqual(self.expense_obj.amount, 3000)
        self.assertEqual(self.expense_obj.status, 'Pending')

        response = self.client.get(
            reverse('view_expense', args=[self.expense_obj.expense_id]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Updated generator fuel')
        self.assertContains(response, 'Rs 3000')

    def test_inventory_edit_prefills_updates_and_view_shows_saved_data(self):
        response = self.client.get(
            reverse('edit_inventory', args=[self.inventory_obj.pk]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Banquet chair')
        self.assertContains(response, f'<option value="{self.category.pk}" selected>')

        response = self.client.post(
            reverse('edit_inventory', args=[self.inventory_obj.pk]),
            {
                'inventory_name': 'Round table',
                'category': str(self.category.pk),
                'inventory_quantity': '20',
                'available_quantity': '15',
                'damage_quantity': '5',
            },
        )

        self.assertRedirects(
            response,
            reverse('inventory'),
            fetch_redirect_response=False,
        )
        self.inventory_obj.refresh_from_db()
        self.assertEqual(self.inventory_obj.inventory_name, 'Round table')
        self.assertEqual(self.inventory_obj.inventory_quantity, 20)
        self.assertEqual(self.inventory_obj.available_quantity, 15)

        response = self.client.get(
            reverse('view_inventory', args=[self.inventory_obj.pk]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Round table')
        self.assertContains(response, '15')

    def test_staff_edit_prefills_updates_and_view_shows_saved_data(self):
        response = self.client.get(
            reverse('edit_staff', args=[self.staff_obj.staff_id]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'value="{self.staff_obj.staff_id}"')
        self.assertContains(response, 'value="Nina Khan"')

        response = self.client.post(
            reverse('edit_staff', args=[self.staff_obj.staff_id]),
            {
                'staff_name': 'Nina Ahmed',
                'staff_email': 'nina@example.com',
                'staff_number': '03001234567',
                'staff_role': 'Accountant',
                'staff_nic_num': '12345-1234567-1',
                'staff_status': 'Inactive',
                'staff_join_date': '2026-01-02',
                'category': 'Finance',
                'Salary_status': 'Paid',
            },
        )

        self.assertRedirects(
            response,
            reverse('staff'),
            fetch_redirect_response=False,
        )
        self.staff_obj.refresh_from_db()
        self.assertEqual(self.staff_obj.staff_name, 'Nina Ahmed')
        self.assertEqual(self.staff_obj.staff_status, 'Inactive')

        response = self.client.get(
            reverse('view_staff', args=[self.staff_obj.staff_id]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Nina Ahmed')
        self.assertContains(response, self.staff_obj.staff_id)

    def test_existing_manager_can_edit_profile_without_changing_verified_email(self):
        manager = staff.objects.create(
            staff_name='Mariam Ali',
            staff_email='mariam@example.com',
            staff_number='03001234568',
            staff_role='Manager',
            staff_nic_num='12345-7654321-1',
            staff_status='Active',
            staff_join_date=date(2025, 6, 1),
            category='Management',
            Salary_status='Paid',
            manager_email_verified=True,
        )
        get_user_model().objects.create_user(
            username='mariam-manager',
            email='mariam@example.com',
            password='test-password',
        )

        response = self.client.post(
            reverse('edit_staff', args=[manager.staff_id]),
            {
                'staff_name': 'Mariam Ahmed',
                'staff_email': 'mariam@example.com',
                'staff_number': '03001234568',
                'staff_role': 'Manager',
                'staff_nic_num': '12345-7654321-1',
                'staff_status': 'Active',
                'staff_join_date': '2025-06-01',
                'category': 'Management',
                'Salary_status': 'Paid',
            },
        )

        self.assertRedirects(
            response,
            reverse('staff'),
            fetch_redirect_response=False,
        )
        manager.refresh_from_db()
        self.assertEqual(manager.staff_name, 'Mariam Ahmed')
        self.assertTrue(manager.manager_email_verified)

        response = self.client.post(
            reverse('edit_staff', args=[manager.staff_id]),
            {
                'staff_name': 'Mariam Ahmed',
                'staff_email': 'new-mariam@example.com',
                'staff_number': '03001234568',
                'staff_role': 'Manager',
                'staff_nic_num': '12345-7654321-1',
                'staff_status': 'Active',
                'staff_join_date': '2025-06-01',
                'category': 'Management',
                'Salary_status': 'Paid',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'Manager email changes must go through the email verification process.',
        )
        manager.refresh_from_db()
        self.assertEqual(manager.staff_email, 'mariam@example.com')


@override_settings(MAILERS={
    'default': {
        'BACKEND': 'django.core.mail.backends.locmem.EmailBackend',
        'OPTIONS': {},
    },
})
class StaffManagerVerificationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='staff-verification-test',
            password='test-password',
        )
        self.client.force_login(self.user)

    def valid_staff_data(self, **overrides):
        data = {
            'staff_name': 'Manager Test',
            'staff_email': 'manager@example.com',
            'staff_number': '03001234567',
            'staff_role': 'Manager',
            'staff_nic_num': '12345-1234567-1',
            'staff_status': 'Active',
            'staff_join_date': '2026-11-19',
            'category': 'worker',
            'Salary_status': 'Unpaid',
        }
        data.update(overrides)
        return data

    def test_manager_gets_verification_then_credentials_only_after_confirmation(self):
        response = self.client.post(
            reverse('staffform'),
            self.valid_staff_data(),
        )

        self.assertRedirects(response, reverse('staffform'), fetch_redirect_response=False)
        self.assertContains(self.client.get(response['Location']), 'verification email has been sent')
        manager = staff.objects.get(staff_email='manager@example.com')
        self.assertFalse(manager.manager_email_verified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['manager@example.com'])
        verification_html = next(
            content
            for content, mimetype in mail.outbox[0].alternatives
            if mimetype == 'text/html'
        )
        verification_path = urlparse(
            re.search(r'href="([^"]+)"', verification_html).group(1)
        ).path

        confirmation_page = self.client.get(verification_path)
        self.assertEqual(confirmation_page.status_code, 200)
        self.assertContains(confirmation_page, 'Confirm your manager email')
        self.assertFalse(get_user_model().objects.filter(email='manager@example.com').exists())

        response = self.client.post(verification_path)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Email confirmed')
        manager.refresh_from_db()
        self.assertTrue(manager.manager_email_verified)
        self.assertEqual(len(mail.outbox), 2)

        credentials = mail.outbox[1].body
        username = re.search(r'Username\s+(\S+)', credentials).group(1)
        password = re.search(r'Temporary password\s+(\S+)', credentials).group(1)
        self.assertRegex(username, r'^managertest\d{4}$')
        self.assertEqual(len(password), 8)
        self.assertTrue(any(character.islower() for character in password))
        self.assertTrue(any(character.isupper() for character in password))
        self.assertTrue(any(character.isdigit() for character in password))
        self.assertTrue(any(not character.isalnum() for character in password))

        manager_user = get_user_model().objects.get(email='manager@example.com')
        self.assertTrue(manager_user.is_staff)
        self.assertTrue(manager_user.check_password(password))
        login_response = self.client.post(
            reverse('login'),
            {'username': username, 'password': password},
        )
        self.assertRedirects(
            login_response,
            reverse('dashboard'),
            fetch_redirect_response=False,
        )
        self.assertEqual(mail.outbox[1].to, ['manager@example.com'])
        self.assertTrue(manager_user.groups.filter(name='Manager').exists())

        self.client.post(verification_path)
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(get_user_model().objects.filter(email='manager@example.com').count(), 1)

    def test_non_manager_is_saved_without_verification_email_or_login_account(self):
        response = self.client.post(
            reverse('staffform'),
            self.valid_staff_data(
                staff_name='Receptionist Test',
                staff_email='',
                staff_role='Receptionist',
                staff_nic_num='12345-1234567-2',
            ),
        )

        self.assertRedirects(response, reverse('staffform'), fetch_redirect_response=False)
        self.assertEqual(staff.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(get_user_model().objects.filter(first_name='Receptionist Test').exists())

    def test_manager_without_email_is_rejected(self):
        response = self.client.post(
            reverse('staffform'),
            self.valid_staff_data(staff_email=''),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'An email address is required for a manager.')
        self.assertEqual(staff.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    @patch(
        'hall_management.views._send_template_email',
        side_effect=SMTPException('mail unavailable'),
    )
    def test_manager_record_is_rolled_back_when_verification_email_fails(self, send_email):
        response = self.client.post(
            reverse('staffform'),
            self.valid_staff_data(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'The verification email could not be sent.')
        self.assertEqual(staff.objects.count(), 0)
        send_email.assert_called_once()


class DeleteRecordTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            username='hall-owner-delete-test',
            password='test-password',
        )
        hall_owner_group, _ = Group.objects.get_or_create(name='Hall Owner')
        self.owner.groups.add(hall_owner_group)
        self.client.force_login(self.owner)

    def create_booking(self):
        return newbooking.objects.create(
            customer_name='Delete Test Customer',
            phone_number='03001234567',
            nic_number='12345-1234567-1',
            customer_email='delete-test@example.com',
            event_name='Delete Test Event',
            event_type='Wedding',
            event_date=date.today() + timedelta(days=1),
            event_guest=20,
            hall_price=50000,
            status='Confirmed',
            event_time='Day',
        )

    def test_hall_owner_can_delete_each_supported_record_type(self):
        booking = self.create_booking()
        payment_record = payment.objects.create(
            booking=booking,
            method='cash',
            amount=Decimal('50000.00'),
            refference_num='DELETE-TEST',
            payment_status='paid',
        )
        expense_record = expense.objects.create(
            expense_title='Delete test expense',
            expense_category='Maintenance',
            date=date.today(),
            amount=1000,
            paid_by='Owner',
            status='Paid',
        )
        staff_record = staff.objects.create(
            staff_name='Delete Test Staff',
            staff_email='delete-staff@example.com',
            staff_number='03001234567',
            staff_role='Worker',
            staff_nic_num='12345-1234567-2',
            staff_status='Active',
        )
        category = InventoryCategory.objects.create(category_name='Delete tests')
        inventory_record = Inventory.objects.create(
            inventory_name='Delete test item',
            category=category,
            inventory_quantity=1,
            available_quantity=1,
            damage_quantity=0,
        )
        records = (
            ('payment', payment_record, 'payments', payment),
            ('expense', expense_record, 'expenses', expense),
            ('staff', staff_record, 'staff', staff),
            ('inventory', inventory_record, 'inventory', Inventory),
        )

        for record_type, record, destination, model in records:
            with self.subTest(record_type=record_type):
                response = self.client.post(
                    reverse('delete_record', args=[record_type, record.pk]),
                )

                self.assertRedirects(response, reverse(destination), fetch_redirect_response=False)
                self.assertFalse(model.objects.filter(pk=record.pk).exists())

    def test_booking_delete_also_deletes_related_payments(self):
        booking = self.create_booking()
        payment_record = payment.objects.create(
            booking=booking,
            method='cash',
            amount=Decimal('50000.00'),
            refference_num='DELETE-BOOKING-TEST',
            payment_status='paid',
        )

        response = self.client.post(
            reverse('delete_record', args=['booking', booking.booking_id]),
        )

        self.assertRedirects(response, reverse('bookings'), fetch_redirect_response=False)
        self.assertFalse(newbooking.objects.filter(pk=booking.pk).exists())
        self.assertFalse(payment.objects.filter(pk=payment_record.pk).exists())

    def test_delete_shows_success_message_after_redirect(self):
        staff_record = staff.objects.create(
            staff_name='Delete Message Staff',
            staff_email='delete-message@example.com',
            staff_number='03001234567',
            staff_role='Worker',
            staff_nic_num='12345-1234567-4',
            staff_status='Active',
        )

        response = self.client.post(
            reverse('delete_record', args=['staff', staff_record.staff_id]),
            follow=True,
        )

        self.assertContains(response, 'Deleted successfully.')
        self.assertContains(response, 'class="toast success"')

    def test_non_owner_cannot_delete_records(self):
        user = get_user_model().objects.create_user(
            username='regular-delete-test',
            password='test-password',
        )
        self.client.force_login(user)
        booking = self.create_booking()

        response = self.client.post(
            reverse('delete_record', args=['booking', booking.booking_id]),
        )

        self.assertEqual(response.status_code, 403)
        self.assertContains(response, 'Only Hall Owner can access this action.', status_code=403)
        self.assertTrue(newbooking.objects.filter(pk=booking.pk).exists())

    def test_delete_endpoint_rejects_get_requests(self):
        booking = self.create_booking()

        response = self.client.get(
            reverse('delete_record', args=['booking', booking.booking_id]),
        )

        self.assertEqual(response.status_code, 405)
        self.assertTrue(newbooking.objects.filter(pk=booking.pk).exists())


class ComplaintCentreTemplateTests(TestCase):
    def test_complaint_centre_renders_empty_state_without_sample_complaints(self):
        user = get_user_model().objects.create_user(
            username='complaint-centre-test',
            password='test-password',
        )
        self.client.force_login(user)

        response = self.client.get(reverse('complain_box'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Complaint centre')
        self.assertContains(response, 'OWNER &amp; MANAGER INBOX')
        self.assertContains(response, 'No complaints have been submitted yet.')
        self.assertNotContains(response, 'Air conditioning was not working')
        self.assertNotContains(response, 'Delay in dinner service')
        self.assertNotContains(response, 'Create complaint')
        self.assertNotContains(response, 'Log a complaint')
        self.assertContains(response, 'complain-box.css')


class SettingsPageFrontendTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='settings-page-test',
            password='test-password',
            first_name='Settings',
            last_name='Tester',
            email='settings@example.com',
        )
        self.client.force_login(self.user)

    def account_payload(self, **overrides):
        data = {
            'username': 'updated-settings-user',
            'profile_name': 'Updated Settings User',
            'profile_email': 'updated-settings@example.com',
            'phone': '+923001112233',
            'email_notifications': 'on',
            'booking_alerts': 'on',
            'payment_alerts': 'on',
            'desktop_sidebar': 'on',
        }
        data.update(overrides)
        return data

    def workspace_payload(self, **overrides):
        data = {
            'venue_name': 'Updated Hall',
            'venue_phone': '+92211234567',
            'venue_email': 'venue@example.com',
            'venue_capacity': '450',
            'venue_address': '12 Main Road',
            'venue_city': 'Lahore',
            'booking_duration': '5',
            'advance_percent': '25',
            'default_status': 'Confirmed',
            'cancellation_policy': 'Deposits can be refunded within 14 days.',
            'currency': 'PKR',
            'payment_methods': 'Cash, bank transfer',
            'invoice_prefix': 'HALL-',
            'tax_rate': '5.00',
            'payment_terms': '21',
        }
        data.update(overrides)
        return data

    def test_settings_page_renders_frontend_preview_sections(self):

        response = self.client.get(reverse('settings'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Personal settings')
        self.assertContains(response, 'Venue information')
        self.assertContains(response, 'Notifications')
        self.assertContains(response, 'Username')
        self.assertContains(response, 'Confirm new password')
        self.assertContains(response, 'Show new password')
        self.assertContains(response, 'Show confirm password')
        self.assertContains(response, 'Shared workspace settings are read-only')
        self.assertContains(response, 'disabled')
        self.assertContains(response, 'css/settings.css')
        self.assertContains(response, 'javascript/settings.js')

    def test_user_can_save_profile_and_personal_preferences(self):
        response = self.client.post(
            reverse('settings'),
            self.account_payload(),
        )

        self.assertRedirects(response, reverse('settings'), fetch_redirect_response=False)
        self.user.refresh_from_db()
        preferences = self.user.hallmaster_preferences
        self.assertEqual(self.user.first_name, 'Updated')
        self.assertEqual(self.user.last_name, 'Settings User')
        self.assertEqual(self.user.username, 'updated-settings-user')
        self.assertEqual(self.user.email, 'updated-settings@example.com')
        self.assertEqual(preferences.phone, '+923001112233')
        self.assertTrue(preferences.email_notifications)
        self.assertFalse(preferences.reminder_alerts)

    def test_user_cannot_take_an_existing_username(self):
        get_user_model().objects.create_user(
            username='taken-settings-name',
            password='test-password',
        )

        response = self.client.post(
            reverse('settings'),
            self.account_payload(username='TAKEN-SETTINGS-NAME'),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'This username is already in use.')
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, 'settings-page-test')

    def test_only_manager_or_admin_can_save_shared_workspace_settings(self):
        response = self.client.post(
            reverse('settings'),
            self.account_payload(**self.workspace_payload()),
        )

        self.assertRedirects(response, reverse('settings'), fetch_redirect_response=False)
        self.assertFalse(
            HallMasterWorkspaceSettings.objects.filter(venue_name='Updated Hall').exists()
        )

        manager_group, _ = Group.objects.get_or_create(name='Manager')
        self.user.groups.add(manager_group)
        response = self.client.post(
            reverse('settings'),
            self.account_payload(**self.workspace_payload()),
        )

        self.assertRedirects(response, reverse('settings'), fetch_redirect_response=False)
        workspace_settings = HallMasterWorkspaceSettings.objects.get(pk=1)
        self.assertEqual(workspace_settings.venue_name, 'Updated Hall')
        self.assertEqual(workspace_settings.default_status, 'Confirmed')
        self.assertEqual(str(workspace_settings.tax_rate), '5.00')

    def test_settings_reject_mismatched_passwords(self):
        response = self.client.post(
            reverse('settings'),
            self.account_payload(
                new_password='B!lly-Wood-2026-Strong-Passphrase',
                confirm_password='not-the-same-password',
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'The passwords do not match.')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('test-password'))

    def test_settings_change_password_and_keep_current_session(self):
        new_password = 'B!lly-Wood-2026-Strong-Passphrase'
        response = self.client.post(
            reverse('settings'),
            self.account_payload(
                new_password=new_password,
                confirm_password=new_password,
            ),
        )

        self.assertRedirects(response, reverse('settings'), fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))
        self.assertEqual(
            self.client.session['_auth_user_id'],
            str(self.user.pk),
        )


class UserDeletionTests(TestCase):
    def setUp(self):
        self.user_model = get_user_model()
        self.owner = self.user_model.objects.create_user(
            username='hall-owner-user-delete-test',
            password='test-password',
        )
        hall_owner_group, _ = Group.objects.get_or_create(name='Hall Owner')
        self.owner.groups.add(hall_owner_group)
        self.client.force_login(self.owner)
        self.target = self.user_model.objects.create_user(
            username='target-user-delete-test',
            password='test-password',
        )

    def test_hall_owner_can_delete_user(self):
        response = self.client.post(reverse('delete_user', args=[self.target.pk]))

        self.assertRedirects(response, reverse('users'), fetch_redirect_response=False)
        self.assertFalse(self.user_model.objects.filter(pk=self.target.pk).exists())

    def test_superuser_can_delete_user(self):
        superuser = self.user_model.objects.create_superuser(
            username='superuser-delete-test',
            email='superuser-delete@example.com',
            password='test-password',
        )
        self.client.force_login(superuser)

        response = self.client.post(reverse('delete_user', args=[self.target.pk]))

        self.assertRedirects(response, reverse('users'), fetch_redirect_response=False)
        self.assertFalse(self.user_model.objects.filter(pk=self.target.pk).exists())

    def test_users_page_shows_delete_action_for_superuser(self):
        superuser = self.user_model.objects.create_superuser(
            username='superuser-user-list-test',
            email='superuser-user-list@example.com',
            password='test-password',
        )
        self.client.force_login(superuser)

        response = self.client.get(reverse('users'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'data-delete-url="{reverse("delete_user", args=[self.target.pk])}"',
        )
        self.assertNotContains(
            response,
            f'data-delete-url="{reverse("delete_user", args=[superuser.pk])}"',
        )

    def test_regular_user_cannot_delete_user(self):
        regular_user = self.user_model.objects.create_user(
            username='regular-user-delete-test',
            password='test-password',
        )
        self.client.force_login(regular_user)

        response = self.client.post(reverse('delete_user', args=[self.target.pk]))

        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.user_model.objects.filter(pk=self.target.pk).exists())

    def test_user_cannot_delete_their_own_account(self):
        response = self.client.post(reverse('delete_user', args=[self.owner.pk]))

        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.user_model.objects.filter(pk=self.owner.pk).exists())

    def test_delete_user_endpoint_rejects_get_requests(self):
        response = self.client.get(reverse('delete_user', args=[self.target.pk]))

        self.assertEqual(response.status_code, 405)
        self.assertTrue(self.user_model.objects.filter(pk=self.target.pk).exists())


@override_settings(
    AXES_ENABLED=True,
    AXES_LOCK_OUT_AT_FAILURE=True,
    AXES_FAILURE_LIMIT=3,
    AXES_LOCKOUT_PARAMETERS=['ip_address'],
    AXES_COOLOFF_TIME=None,
)
class AxesUserUnlockTests(TestCase):
    def setUp(self):
        self.user_model = get_user_model()
        self.admin = self.user_model.objects.create_superuser(
            username='superuser-axes-unlock-test',
            email='superuser-axes-unlock@example.com',
            password='test-password',
        )
        self.target = self.user_model.objects.create_user(
            username='target-axes-unlock-test',
            password='test-password',
        )
        self.client.force_login(self.admin)
        self.ip_address = '127.0.0.1'

    def create_attempt(self, username, failures=3):
        return AccessAttempt.objects.create(
            username=username,
            ip_address=self.ip_address,
            user_agent='axes-unlock-test',
            http_accept='*/*',
            path_info='/login/',
            get_data='',
            post_data='',
            failures_since_start=failures,
        )

    def test_users_page_shows_unlock_for_accounts_on_locked_ip(self):
        self.create_attempt(self.target.username)

        response = self.client.get(reverse('users'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'action="{reverse("unlock_user", args=[self.target.pk])}"',
        )
        self.assertContains(response, 'Axes locks by IP address here.')

    def test_unlock_clears_the_active_lockout_group(self):
        self.create_attempt(self.target.username)
        self.create_attempt('another-account-on-same-ip', failures=1)

        response = self.client.post(
            reverse('unlock_user', args=[self.target.pk]),
        )

        self.assertRedirects(response, reverse('users'), fetch_redirect_response=False)
        self.assertFalse(
            AccessAttempt.objects.filter(ip_address=self.ip_address).exists(),
        )

        login_response = self.client.post(
            reverse('login'),
            {'username': self.target.username, 'password': 'wrong-password'},
        )

        self.assertContains(login_response, '2 login attempts remaining.')

    def test_regular_user_cannot_unlock_accounts(self):
        self.create_attempt(self.target.username)
        regular_user = self.user_model.objects.create_user(
            username='regular-axes-unlock-test',
            password='test-password',
        )
        self.client.force_login(regular_user)

        response = self.client.post(
            reverse('unlock_user', args=[self.target.pk]),
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(
            AccessAttempt.objects.filter(ip_address=self.ip_address).exists(),
        )

    def test_unlock_endpoint_rejects_get_requests(self):
        self.create_attempt(self.target.username)

        response = self.client.get(reverse('unlock_user', args=[self.target.pk]))

        self.assertEqual(response.status_code, 405)
        self.assertTrue(
            AccessAttempt.objects.filter(ip_address=self.ip_address).exists(),
        )


class InvoiceTemplateTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='invoice-template-test',
            password='test-password',
        )
        self.client.force_login(self.user)

    def create_booking(self, **overrides):
        booking_data = {
            'customer_name': 'Invoice Customer',
            'phone_number': '03001234567',
            'nic_number': '12345-1234567-1',
            'customer_email': 'invoice@example.com',
            'event_name': 'Wedding Reception',
            'event_type': 'Wedding',
            'event_date': date.today() + timedelta(days=30),
            'event_guest': 120,
            'hall_price': 100000,
            'status': 'Confirmed',
            'event_time': 'Day',
        }
        booking_data.update(overrides)
        booking = newbooking.objects.create(**booking_data)
        hall = Hall_portion.objects.create(
            portion_name=f'H{newbooking.objects.count()}',
            portion_capacity=200,
        )
        booking.event_hall.add(hall)
        return booking

    def test_invoices_page_renders_booking_and_calculates_paid_and_balance(self):
        booking = self.create_booking(advance_amount=20000)
        payment.objects.create(
            booking=booking,
            method='cash',
            amount=Decimal('100000.00'),
            refference_num='None',
            payment_status='Advance',
        )
        payment.objects.create(
            booking=booking,
            method='cash',
            amount=Decimal('30000.00'),
            refference_num='INVOICE-PAID',
            payment_status='paid',
        )
        payment.objects.create(
            booking=booking,
            method='cash',
            amount=Decimal('10000.00'),
            refference_num='INVOICE-PENDING',
            payment_status='pending',
        )

        response = self.client.get(reverse('invoices'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, booking.booking_id.replace('BK-', 'INV-', 1))
        self.assertContains(response, 'Invoice Customer')
        self.assertContains(response, 'Rs 100,000')
        self.assertContains(response, 'Rs 50,000')
        self.assertNotContains(response, 'Venue and event package')
        self.assertContains(response, 'invoice-template.css')
        self.assertContains(response, 'Invoice register')
        self.assertContains(response, 'See invoice')
        self.assertContains(
            response,
            f'href="{reverse("invoice_detail", args=[booking.booking_id.replace("BK-", "INV-", 1)])}?popup=1"',
        )

    def test_invoice_register_filters_database_invoices(self):
        paid_booking = self.create_booking(
            customer_name='Paid Invoice Customer',
            customer_email='paid-invoice@example.com',
            hall_price=50000,
        )
        payment.objects.create(
            booking=paid_booking,
            method='cash',
            amount=Decimal('50000.00'),
            refference_num='PAID-INVOICE',
            payment_status='paid',
        )
        self.create_booking(
            customer_name='Pending Invoice Customer',
            customer_email='pending-invoice@example.com',
        )

        response = self.client.get(
            reverse('invoices'),
            {'search': 'Paid Invoice Customer', 'status': 'paid'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page_obj'].paginator.count, 1)
        self.assertEqual(response.context['invoice_list'][0]['booking'], paid_booking.booking_id)

    def test_invoice_register_paginates_and_preserves_filters(self):
        for index in range(11):
            self.create_booking(customer_name=f'Pagination Customer {index}')

        response = self.client.get(
            reverse('invoices'),
            {'search': 'Pagination Customer', 'status': 'pending', 'page': 2},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page_obj'].number, 2)
        self.assertEqual(len(response.context['invoice_list']), 1)
        self.assertContains(response, 'search=Pagination%20Customer&amp;status=pending&amp;page=1')

    def test_invoice_register_marks_past_unpaid_bookings_overdue(self):
        overdue_booking = self.create_booking(
            event_date=date.today() - timedelta(days=1),
        )

        response = self.client.get(reverse('invoices'), {'status': 'overdue'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['invoice_list'][0]['booking'], overdue_booking.booking_id)
        self.assertEqual(response.context['invoice_list'][0]['status'], 'overdue')

    def test_invoice_detail_uses_current_booking_and_payments(self):
        booking = self.create_booking(advance_amount=25000)
        invoice_id = booking.booking_id.replace('BK-', 'INV-', 1)

        response = self.client.get(f'{reverse("invoice_detail", args=[invoice_id])}?popup=1')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, invoice_id)
        self.assertContains(response, 'Invoice Customer')
        self.assertContains(response, 'H1')
        self.assertContains(response, 'Rs 25,000')
        self.assertContains(response, 'Rs 75,000')
        self.assertContains(response, 'TERMS &amp; CONDITIONS')
        self.assertContains(response, 'window.print()')
        self.assertNotContains(response, 'Main navigation')

    def test_generated_invoice_pdf_has_complete_single_page_layout(self):
        booking = self.create_booking(advance_amount=25000)
        invoice_id = booking.booking_id.replace('BK-', 'INV-', 1)
        pdf = _build_invoice_pdf(_build_invoice(booking), invoice_id)
        reader = PdfReader(BytesIO(pdf))

        self.assertEqual(len(reader.pages), 1)
        page_text = reader.pages[0].extract_text()
        for expected_text in (
            'ROYAL PALACE HALL',
            invoice_id,
            booking.customer_email,
            'PAYMENT NOTE',
            'Balance due',
            'TERMS & CONDITIONS',
            'Karachi, Pakistan',
        ):
            self.assertIn(expected_text, page_text)

    def test_invoice_detail_returns_404_for_unknown_invoice(self):
        response = self.client.get(reverse('invoice_detail', args=['INV-2099-999']))

        self.assertEqual(response.status_code, 404)

    def test_invoice_register_has_no_fake_invoice_when_no_bookings_exist(self):
        response = self.client.get(reverse('invoices'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No invoices yet.')
        self.assertNotContains(response, 'INV-2026-126')
