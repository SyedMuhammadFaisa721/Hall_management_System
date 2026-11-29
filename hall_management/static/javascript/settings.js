document.querySelectorAll('[data-settings-password-toggle]').forEach(function (toggle) {
  toggle.addEventListener('click', function () {
    const password = document.getElementById(toggle.dataset.settingsPasswordToggle);
    if (!password) return;

    const isVisible = password.type === 'text';
    password.type = isVisible ? 'password' : 'text';
    toggle.setAttribute('aria-pressed', String(!isVisible));
    toggle.setAttribute(
      'aria-label',
      isVisible
        ? 'Show ' + (password.id === 'new-password' ? 'new' : 'confirm') + ' password'
        : 'Hide ' + (password.id === 'new-password' ? 'new' : 'confirm') + ' password'
    );
  });
});
