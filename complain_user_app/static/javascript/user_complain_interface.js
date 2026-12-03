(() => {
  const themeButtons = document.querySelectorAll('[data-theme-choice]');
  const themeColor = document.querySelector('meta[name="theme-color"]');
  let initialTheme = 'dark';

  try {
    const savedTheme = localStorage.getItem('hallmaster-theme');
    if (savedTheme === 'light' || savedTheme === 'dark') {
      initialTheme = savedTheme;
    }
  } catch (error) {
    console.error('Unable to read the HallMaster theme preference.', error);
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    themeButtons.forEach(function (button) {
      const selected = button.dataset.themeChoice === theme;
      button.setAttribute('aria-pressed', String(selected));
      button.setAttribute(
        'aria-label',
        'Switch to ' + (button.dataset.themeChoice === 'light' ? 'day' : 'night') + ' theme'
      );
    });

    if (themeColor) {
      themeColor.setAttribute('content', theme === 'light' ? '#F7F4ED' : '#07090b');
    }

    window.dispatchEvent(new CustomEvent('hallmaster:themechange', { detail: { theme: theme } }));
  }

  applyTheme(initialTheme);

  themeButtons.forEach(function (button) {
    button.addEventListener('click', function () {
      const theme = button.dataset.themeChoice;
      if (theme !== 'light' && theme !== 'dark') return;

      applyTheme(theme);
      try {
        localStorage.setItem('hallmaster-theme', theme);
      } catch (error) {
        console.error('Unable to save the HallMaster theme preference.', error);
      }
    });
  });
})();

document.addEventListener('click', function (event) {
  const closeButton = event.target.closest('.form-feedback-close');
  if (!closeButton) return;

  const feedback = closeButton.closest('.form-feedback');
  if (feedback) feedback.remove();
});

document.addEventListener('DOMContentLoaded', function () {
  const detailsField = document.getElementById('details');
  const detailsCount = document.getElementById('details-count');
  const attachmentField = document.getElementById('attachment');
  const attachmentName = document.getElementById('attachment-name');
  const uploadControl = document.querySelector('.upload-control');
  const messageModeTabs = document.querySelectorAll('.message-mode-tab');
  const voiceModeTab = document.getElementById('voice-mode-tab');
  const textModeTab = document.getElementById('text-mode-tab');
  const voiceModePanel = document.getElementById('voice-mode-panel');
  const textModePanel = document.getElementById('text-mode-panel');
  const messageModeField = document.getElementById('message-mode');
  const complaintForm = document.querySelector('.complaint-form');
  const voiceRecorder = document.querySelector('.voice-recorder');
  const voiceFileField = document.getElementById('voice-recording-file');
  const voiceStartButton = document.getElementById('voice-record-start');
  const voiceStopButton = document.getElementById('voice-record-stop');
  const voiceRemoveButton = document.getElementById('voice-record-remove');
  const voiceDiscardDialog = document.getElementById('voice-discard-dialog');
  const voiceDiscardCancelButton = document.getElementById('voice-discard-cancel');
  const voiceDiscardConfirmButton = document.getElementById('voice-discard-confirm');
  const voiceStatus = document.getElementById('voice-record-status');
  const voiceDuration = document.getElementById('voice-record-duration');
  const voicePreview = document.getElementById('voice-record-preview');
  const maximumRecordingMs = 3 * 60 * 1000;
  const maximumEvidenceBytes = 10 * 1024 * 1024;
  const maximumVoiceBytes = 20 * 1024 * 1024;

  if (detailsField && detailsCount) {
    const updateDetailsCount = function () {
      detailsCount.textContent = detailsField.value.length + ' / ' + detailsField.maxLength + ' characters';
    };

    detailsField.addEventListener('input', updateDetailsCount);
    detailsField.addEventListener('input', function () {
      detailsField.setCustomValidity('');
    });
    updateDetailsCount();
  }

  if (attachmentField && attachmentName && uploadControl) {
    attachmentField.addEventListener('change', function () {
      const selectedFile = attachmentField.files && attachmentField.files[0];
      if (selectedFile && selectedFile.size > maximumEvidenceBytes) {
        attachmentField.value = '';
        attachmentName.textContent = 'Evidence must be 10 MB or smaller';
        uploadControl.classList.remove('has-file');
        attachmentField.setCustomValidity('Evidence files must be 10 MB or smaller.');
        attachmentField.reportValidity();
        return;
      }
      attachmentField.setCustomValidity('');
      attachmentName.textContent = selectedFile ? selectedFile.name : 'Choose a file to attach';
      uploadControl.classList.toggle('has-file', Boolean(selectedFile));
    });
  }

  let activeMessageMode = 'voice';
  let mediaRecorder = null;
  let mediaStream = null;
  let recordingChunks = [];
  let previewUrl = '';
  let recordingTimer = null;
  let recordingStartedAt = 0;
  let recordingFailed = false;
  let recordingLimitReached = false;
  let requestingMicrophone = false;
  let spacebarHeld = false;
  let recordingWithSpacebar = false;

  const setMessageMode = function (mode) {
    if (mode !== 'voice' && mode !== 'text') return;
    if (requestingMicrophone || (mediaRecorder && mediaRecorder.state === 'recording')) return;

    activeMessageMode = mode;
    const voiceSelected = mode === 'voice';
    voiceModeTab.setAttribute('aria-selected', String(voiceSelected));
    textModeTab.setAttribute('aria-selected', String(!voiceSelected));
    voiceModeTab.tabIndex = voiceSelected ? 0 : -1;
    textModeTab.tabIndex = voiceSelected ? -1 : 0;
    voiceModePanel.hidden = !voiceSelected;
    textModePanel.hidden = voiceSelected;
    detailsField.disabled = voiceSelected;
    voiceFileField.disabled = !voiceSelected;
    messageModeField.value = mode;
    detailsField.setCustomValidity('');
  };

  if (
    voiceModeTab &&
    textModeTab &&
    voiceModePanel &&
    textModePanel &&
    messageModeField &&
    complaintForm &&
    detailsField &&
    voiceRecorder &&
    voiceFileField &&
    voiceStartButton &&
    voiceStopButton &&
    voiceRemoveButton &&
    voiceStatus &&
    voiceDuration &&
    voicePreview
  ) {
    const formatDuration = function (milliseconds) {
      const totalSeconds = Math.floor(milliseconds / 1000);
      const minutes = Math.floor(totalSeconds / 60).toString().padStart(2, '0');
      const seconds = (totalSeconds % 60).toString().padStart(2, '0');
      return minutes + ':' + seconds;
    };

    const stopMediaTracks = function () {
      if (mediaStream) {
        mediaStream.getTracks().forEach(function (track) {
          track.stop();
        });
        mediaStream = null;
      }
    };

    const stopRecordingTimer = function () {
      if (recordingTimer !== null) {
        window.clearInterval(recordingTimer);
        recordingTimer = null;
      }
    };

    const setRecordingControls = function (isRecording) {
      voiceRecorder.classList.toggle('is-recording', isRecording);
      voiceStartButton.disabled = isRecording || requestingMicrophone;
      voiceStartButton.setAttribute('aria-pressed', String(isRecording));
      voiceStartButton.setAttribute(
        'aria-label',
        isRecording ? 'Recording in progress' : 'Start voice recording'
      );
      voiceStopButton.hidden = !isRecording;
      voiceStopButton.disabled = false;
      messageModeTabs.forEach(function (tab) {
        tab.disabled = isRecording || requestingMicrophone;
      });
    };

    const clearRecordingPreview = function () {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
        previewUrl = '';
      }
      voicePreview.pause();
      voicePreview.removeAttribute('src');
      voicePreview.load();
      voicePreview.hidden = true;
      voiceFileField.value = '';
      voiceRemoveButton.hidden = true;
      voiceDuration.textContent = '00:00';
    };

    const stopRecording = function () {
      if (mediaRecorder && mediaRecorder.state === 'recording') {
        voiceStopButton.disabled = true;
        mediaRecorder.stop();
      }
    };

    const startRecording = async function (holdToTalk) {
      if (requestingMicrophone || (mediaRecorder && mediaRecorder.state === 'recording')) return;

      if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== 'function' ||
          typeof window.MediaRecorder === 'undefined') {
        voiceStatus.textContent = 'Voice recording is not supported by this browser.';
        return;
      }

      requestingMicrophone = true;
      setRecordingControls(false);
      voiceStatus.textContent = 'Requesting microphone access…';

      try {
        mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });

        if (holdToTalk && !spacebarHeld) {
          stopMediaTracks();
          requestingMicrophone = false;
          setRecordingControls(false);
          voiceStatus.textContent = 'Click to Record';
          return;
        }

        const supportedMimeTypes = [
          'audio/webm;codecs=opus',
          'audio/webm',
          'audio/mp4',
          'audio/ogg;codecs=opus'
        ];
        const mimeType = typeof window.MediaRecorder.isTypeSupported === 'function'
          ? supportedMimeTypes.find(function (type) {
            return window.MediaRecorder.isTypeSupported(type);
          })
          : '';

        mediaRecorder = mimeType
          ? new window.MediaRecorder(mediaStream, { mimeType: mimeType })
          : new window.MediaRecorder(mediaStream);
        recordingChunks = [];
        recordingFailed = false;
        recordingLimitReached = false;

        mediaRecorder.addEventListener('dataavailable', function (event) {
          if (event.data.size > 0) recordingChunks.push(event.data);
        });

        mediaRecorder.addEventListener('error', function (event) {
          recordingFailed = true;
          console.error('Voice recording failed.', event.error);
          voiceStatus.textContent = 'Recording failed. Please try again.';
          if (mediaRecorder.state === 'recording') stopRecording();
        });

        mediaRecorder.addEventListener('stop', function () {
          stopRecordingTimer();
          stopMediaTracks();
          requestingMicrophone = false;
          recordingWithSpacebar = false;
          setRecordingControls(false);

          if (recordingFailed) return;

          const recordedType = mediaRecorder.mimeType ||
            (recordingChunks.length ? recordingChunks[0].type : '') ||
            'audio/webm';
          const recording = new Blob(recordingChunks, { type: recordedType });
          if (!recording.size) {
            voiceStatus.textContent = 'No audio was captured. Please try again.';
            return;
          }

          const fileExtension = recordedType.indexOf('mp4') !== -1
            ? 'm4a'
            : recordedType.indexOf('ogg') !== -1
              ? 'ogg'
              : 'webm';

          try {
            const recordingFile = new File(
              [recording],
              'voice-complaint.' + fileExtension,
              { type: recordedType }
            );
            if (recordingFile.size > maximumVoiceBytes) {
              clearRecordingPreview();
              voiceStatus.textContent = 'Recording is larger than 20 MB. Please make a shorter recording.';
              return;
            }
            const fileTransfer = new DataTransfer();
            fileTransfer.items.add(recordingFile);
            voiceFileField.files = fileTransfer.files;
          } catch (error) {
            console.error('Unable to attach the recorded audio in this browser.', error);
            voiceStatus.textContent = 'Recording preview is ready, but this browser could not attach the audio file.';
          }

          if (previewUrl) URL.revokeObjectURL(previewUrl);
          previewUrl = URL.createObjectURL(recording);
          voicePreview.src = previewUrl;
          voicePreview.hidden = false;
          voiceRemoveButton.hidden = false;
          voiceDuration.textContent = formatDuration(Date.now() - recordingStartedAt);
          voiceStatus.textContent = recordingLimitReached
            ? 'Three-minute limit reached. Recording ready to preview.'
            : 'Recording ready to preview.';
        });

        mediaRecorder.start();
        clearRecordingPreview();
        requestingMicrophone = false;
        recordingStartedAt = Date.now();
        setRecordingControls(true);
        voiceStatus.textContent = 'Recording in progress…';
        voiceDuration.textContent = '00:00';
        recordingTimer = window.setInterval(function () {
          const elapsed = Date.now() - recordingStartedAt;
          voiceDuration.textContent = formatDuration(Math.min(elapsed, maximumRecordingMs));
          if (elapsed >= maximumRecordingMs) {
            recordingLimitReached = true;
            stopRecording();
          }
        }, 1000);
      } catch (error) {
        stopMediaTracks();
        requestingMicrophone = false;
        setRecordingControls(false);
        console.error('Unable to start voice recording.', error);
        voiceStatus.textContent = error.name === 'NotAllowedError' || error.name === 'PermissionDeniedError'
          ? 'Microphone access was denied. Allow microphone access and try again.'
          : 'Unable to start recording. Check microphone access and try again.';
      }
    };

    voiceModeTab.addEventListener('click', function () {
      setMessageMode('voice');
    });
    textModeTab.addEventListener('click', function () {
      setMessageMode('text');
    });

    const messageModeTablist = voiceModeTab.parentElement;
    messageModeTablist.addEventListener('keydown', function (event) {
      if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
      event.preventDefault();
      const nextMode = activeMessageMode === 'voice' ? 'text' : 'voice';
      setMessageMode(nextMode);
      (nextMode === 'voice' ? voiceModeTab : textModeTab).focus();
    });

    voiceStartButton.addEventListener('click', function () {
      startRecording(false);
    });
    voiceStartButton.addEventListener('keydown', function (event) {
      if (event.code !== 'Space' || event.repeat) return;
      event.preventDefault();
      spacebarHeld = true;
      recordingWithSpacebar = true;
      startRecording(true);
    });
    window.addEventListener('keyup', function (event) {
      if (event.code !== 'Space' || !spacebarHeld) return;
      event.preventDefault();
      spacebarHeld = false;
      if (recordingWithSpacebar) {
        recordingWithSpacebar = false;
        stopRecording();
      }
    });

    voiceStopButton.addEventListener('click', stopRecording);
    const discardRecording = function () {
      clearRecordingPreview();
      voiceStatus.textContent = 'Recording discarded. You can make another recording.';
    };

    voiceRemoveButton.addEventListener('click', function () {
      if (voiceDiscardDialog && typeof voiceDiscardDialog.showModal === 'function') {
        voiceDiscardDialog.showModal();
        return;
      }

      if (window.confirm('Do you want to discard this recording?')) discardRecording();
    });

    if (voiceDiscardCancelButton && voiceDiscardDialog) {
      voiceDiscardCancelButton.addEventListener('click', function () {
        voiceDiscardDialog.close();
      });
    }

    if (voiceDiscardConfirmButton && voiceDiscardDialog) {
      voiceDiscardConfirmButton.addEventListener('click', function () {
        voiceDiscardDialog.close();
        discardRecording();
      });
    }

    if (voiceDiscardDialog) {
      voiceDiscardDialog.addEventListener('click', function (event) {
        if (event.target === voiceDiscardDialog) voiceDiscardDialog.close();
      });
    }

    if (complaintForm) {
      complaintForm.addEventListener('submit', function (event) {
        if (requestingMicrophone) {
          event.preventDefault();
          voiceStatus.textContent = 'Wait for microphone access before sending your complaint.';
          voiceStartButton.focus();
          return;
        }

        if (mediaRecorder && mediaRecorder.state === 'recording') {
          event.preventDefault();
          voiceStatus.textContent = 'Stop recording before sending your complaint.';
          voiceStopButton.focus();
          return;
        }

        if (activeMessageMode === 'voice') {
          if (!voiceFileField.files || !voiceFileField.files.length) {
            event.preventDefault();
            voiceStatus.textContent = 'Please record a voice message, or switch to Type Message.';
            voiceStartButton.focus();
          }
          return;
        }

        const detailsText = detailsField.value.trim();
        if (detailsText.length < 10) {
          event.preventDefault();
          detailsField.setCustomValidity('Please write at least 10 characters.');
          detailsField.reportValidity();
        }
      });
    }

    setMessageMode(complaintForm.dataset.initialMode === 'text' ? 'text' : 'voice');
    voiceDuration.textContent = '00:00';
  }
});
