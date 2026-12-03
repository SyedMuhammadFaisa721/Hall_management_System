import hashlib
import hmac
import mimetypes
import os
from datetime import timedelta

from axes.helpers import get_client_ip_address
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .forms import ComplaintSubmissionForm
from .models import complain_box


COMPLAINT_SUBMISSION_LIMIT = 3
COMPLAINT_SUBMISSION_WINDOW = timedelta(minutes=15)


def _submission_fingerprint(request):
    client_ip = get_client_ip_address(request) or request.META.get('REMOTE_ADDR', '')
    if not client_ip:
        return ''
    return hmac.new(
        settings.SECRET_KEY.encode('utf-8'),
        client_ip.encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()


def user_complain_interface(request):
    initial_mode = 'voice'
    if request.method == 'POST':
        # A low-friction honeypot catches basic automated form submissions.
        if request.POST.get('website', '').strip():
            messages.success(request, 'Your concern was submitted successfully.')
            return redirect('user_complain_interface')

        form = ComplaintSubmissionForm(request.POST, request.FILES)
        initial_mode = 'text' if request.POST.get('message_mode') == 'text' else 'voice'
        if form.is_valid():
            fingerprint = _submission_fingerprint(request)
            if fingerprint:
                window_start = timezone.now() - COMPLAINT_SUBMISSION_WINDOW
                recent_submissions = complain_box.objects.filter(
                    submission_fingerprint=fingerprint,
                    created_at__gte=window_start,
                ).count()
                if recent_submissions >= COMPLAINT_SUBMISSION_LIMIT:
                    form.add_error(
                        None,
                        'Too many complaints were submitted from this network. Please try again in 15 minutes.',
                    )
                    response = render(
                        request,
                        'user_complain_interface.html',
                        {'form': form, 'initial_mode': initial_mode},
                        status=429,
                    )
                    response['Retry-After'] = str(int(COMPLAINT_SUBMISSION_WINDOW.total_seconds()))
                    return response

            complaint = form.save(commit=False)
            complaint.submission_fingerprint = fingerprint
            complaint.save()
            messages.success(
                request,
                f'Your concern was submitted successfully. Reference: {complaint.complain_id}.',
            )
            return redirect('user_complain_interface')
    else:
        form = ComplaintSubmissionForm()

    return render(
        request,
        'user_complain_interface.html',
        {'form': form, 'initial_mode': initial_mode},
    )


@login_required(login_url='login')
def complaint_upload(request, complain_id, file_kind):
    complaint = get_object_or_404(complain_box, complain_id=complain_id)
    if file_kind == 'voice':
        uploaded_file = complaint.voice_complain
        as_attachment = False
    elif file_kind == 'evidence':
        uploaded_file = complaint.evidence
        as_attachment = not (
            uploaded_file
            and uploaded_file.name.lower().endswith(('.jpg', '.jpeg', '.png'))
        )
    else:
        raise Http404('Complaint file not found.')

    if not uploaded_file:
        raise Http404('Complaint file not found.')

    filename = os.path.basename(uploaded_file.name)
    try:
        file_handle = uploaded_file.open('rb')
    except FileNotFoundError as error:
        raise Http404('Complaint file not found.') from error

    response = FileResponse(
        file_handle,
        as_attachment=as_attachment,
        filename=filename,
        content_type=mimetypes.guess_type(filename)[0] or 'application/octet-stream',
    )
    response['X-Content-Type-Options'] = 'nosniff'
    return response

# Create your views here.
