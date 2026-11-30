// Map of the most searched word by country. The data is in the #dashboard-map element.
(function () {
    var container = document.getElementById('country-map');
    if (!container) return;  // there is no data

    var countries = JSON.parse(document.getElementById('dashboard-map').textContent).countries;
    var select = document.getElementById('country-select');
    var panel = document.getElementById('country-words');
    var style = getComputedStyle(document.querySelector('.dashboard'));
    function color(name) { return style.getPropertyValue(name).trim(); }
    function has(code) { return Object.prototype.hasOwnProperty.call(countries, code); }
    function plural(count) { return count + (count === 1 ? ' search' : ' searches'); }

    // textContent and not innerHTML: the words are written by the users
    function add(parent, tag, text) {
        var element = document.createElement(tag);
        if (text) element.textContent = text;
        parent.appendChild(element);
        return element;
    }

    function showCountry(code) {
        panel.textContent = '';
        if (!has(code)) {
            select.value = '';
            add(panel, 'p', code ? 'There is no data to show for this country.' : 'No country selected.')
                .className = 'dash-note';
            return;
        }
        var data = countries[code];
        select.value = code;
        add(panel, 'h4', data.country);
        add(panel, 'p', plural(data.searches)).className = 'dash-note';
        var list = add(panel, 'ol');
        data.words.forEach(function (item) {
            var row = add(list, 'li');
            add(row, 'strong', item.word);
            add(row, 'span', ' ' + plural(item.searches));
        });
    }
    select.addEventListener('change', function () { showCountry(select.value); });

    if (!window.jsVectorMap) {  // no internet connection: the list and the table still work
        container.className = 'dash-empty';
        container.textContent = 'The map could not be loaded. Use the list of countries or the table.';
        return;
    }

    var scale = {};
    [1, 2, 3, 4].forEach(function (level) { scale['level' + level] = color('--dash-level-' + level); });
    var values = {};
    Object.keys(countries).forEach(function (code) { values[code] = 'level' + countries[code].level; });

    new jsVectorMap({
        selector: '#country-map',
        map: 'world',
        zoomOnScroll: false,  // the wheel must scroll the page
        regionStyle: {
            initial: {fill: color('--dash-level-0'), stroke: '#ffffff', strokeWidth: 0.5},
            hover: {fillOpacity: 0.75, cursor: 'pointer'}
        },
        series: {regions: [{attribute: 'fill', scale: scale, values: values}]},
        onRegionTooltipShow: function (event, tooltip, code) {
            if (has(code)) {
                tooltip.text(countries[code].country + ': ' + countries[code].words[0].word);
            } else {
                tooltip.text(tooltip.text() + ': no data to show');
            }
        },
        onRegionClick: function (event, code) { showCountry(code); }
    });
})();
