import mimetypes
import os

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render

from .forms import ComplaintSubmissionForm
from .models import complain_box


def user_complain_interface(request):
    initial_mode = 'voice'
    if request.method == 'POST':
        form = ComplaintSubmissionForm(request.POST, request.FILES)
        initial_mode = 'text' if request.POST.get('message_mode') == 'text' else 'voice'
        if form.is_valid():
            complaint = form.save()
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
