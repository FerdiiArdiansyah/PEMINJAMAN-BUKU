/* ============================================================
   Perpustakaan Digital – Main JS
   ============================================================ */

/**
 * Toggle password field visibility.
 * @param {string} inputId - ID of the password input element
 * @param {HTMLElement} btn  - The toggle button element
 */
function togglePassword(inputId, btn) {
    const input = document.getElementById(inputId);
    if (!input) return;
    const icon = btn.querySelector('i');
    if (input.type === 'password') {
        input.type = 'text';
        if (icon) { icon.classList.replace('bi-eye', 'bi-eye-slash'); }
    } else {
        input.type = 'password';
        if (icon) { icon.classList.replace('bi-eye-slash', 'bi-eye'); }
    }
}

/* Auto-dismiss alerts after 5 seconds */
document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('.alert.alert-dismissible').forEach(function (alert) {
        setTimeout(function () {
            const bsAlert = bootstrap.Alert.getOrCreateInstance(alert);
            if (bsAlert) bsAlert.close();
        }, 5000);
    });
});
