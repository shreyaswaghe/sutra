/* Auto-focus the search input whenever a dcc.Dropdown is opened by clicking
   its arrow or value area. Without this, the dropdown opens but typing does
   not filter until the user clicks inside the list again. */
document.addEventListener('click', function (e) {
    var control = e.target.closest('.Select-control');
    if (!control) return;
    var container = control.closest('.Select');
    if (!container) return;
    requestAnimationFrame(function () {
        if (container.classList.contains('is-open')) {
            var input = container.querySelector('.Select-input input');
            if (input) input.focus();
        }
    });
});
