(function () {
  const backdrop = document.querySelector('#delete-confirmation');
  if (!backdrop) return;

  const dialog = backdrop.querySelector('[role="dialog"]');
  const form = backdrop.querySelector('#delete-confirmation-form');
  const message = backdrop.querySelector('#delete-confirmation-message');
  const cancelButton = backdrop.querySelector('[data-delete-cancel]');
  let activeTrigger = null;

  function closeDialog() {
    backdrop.classList.remove('open');
    backdrop.hidden = true;
    document.body.classList.remove('modal-open');
    if (activeTrigger) activeTrigger.focus();
    activeTrigger = null;
  }

  function openDialog(trigger) {
    if (!trigger.dataset.deleteUrl) {
      console.error('Delete confirmation trigger is missing its delete URL.');
      return;
    }

    activeTrigger = trigger;
    const label = trigger.dataset.deleteLabel || 'this item';
    const warning = trigger.dataset.deleteWarning || 'This action cannot be undone.';
    form.action = trigger.dataset.deleteUrl;
    message.textContent = `Delete "${label}"? ${warning}`;
    backdrop.hidden = false;
    backdrop.classList.add('open');
    document.body.classList.add('modal-open');
    cancelButton.focus();
  }

  document.addEventListener('click', function (event) {
    const trigger = event.target.closest('[data-delete-confirm]');
    if (trigger) {
      event.preventDefault();
      openDialog(trigger);
      return;
    }

    if (event.target.closest('[data-delete-close], [data-delete-cancel]')) {
      closeDialog();
      return;
    }

    if (event.target === backdrop) closeDialog();
  });

  dialog.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') {
      closeDialog();
      return;
    }

    if (event.key !== 'Tab') return;
    const focusable = Array.from(dialog.querySelectorAll('button:not([hidden])'));
    const first = focusable[0];
    const last = focusable[focusable.length - 1];

    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });
})();
