// Shared client-side validation for every search form (class "search-form").
// Blocks empty / whitespace-only queries and trims the text before sending it.
document.querySelectorAll('form.search-form').forEach(function (form) {
    var input = form.querySelector('input[name="q"]');
    var error = form.querySelector('.search-error');

    form.addEventListener('submit', function (event) {
        var value = input.value.trim();
        if (!value) {
            event.preventDefault();
            input.classList.add('is-invalid');
            if (error) error.classList.replace('d-none', 'd-block');
            input.focus();
            return;
        }
        input.value = value;
    });

    input.addEventListener('input', function () {
        input.classList.remove('is-invalid');
        if (error) error.classList.replace('d-block', 'd-none');
    });
});

// Filters: submit the form right away when a select (sort / rating) changes
document.querySelectorAll('form.search-form select.auto-submit').forEach(function (select) {
    select.addEventListener('change', function () {
        select.form.requestSubmit();
    });
});

// Ranking selector (header): reload the current page with ?algo=<key>.
// The server stores the choice in the session, so the current results are re-ranked
// and every next search uses the same algorithm.
var algoSelect = document.getElementById('algo-select');
if (algoSelect) {
    algoSelect.addEventListener('change', function () {
        var url = new URL(window.location.href);
        url.searchParams.set('algo', algoSelect.value);
        window.location.href = url.toString();
    });
}
