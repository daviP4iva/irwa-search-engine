// Draws the charts of the dashboard. The data is in the #dashboard-charts element.
(function () {
    var charts = JSON.parse(document.getElementById('dashboard-charts').textContent);

    if (!window.Chart) {  // no internet connection: show the tables
        document.querySelectorAll('.dash-chart').forEach(function (box) {
            box.className = 'dash-empty';
            box.textContent = 'The chart could not be loaded. The values are in the table.';
        });
        document.querySelectorAll('.dash-table').forEach(function (table) { table.open = true; });
        return;
    }

    var NARROW_WIDTH = 450;  // pixels
    var NARROW_LABEL = 16;   // characters
    var style = getComputedStyle(document.querySelector('.dashboard'));
    function color(name) { return style.getPropertyValue(name).trim(); }

    function format(value, unit) {
        if (value === null) return 'No data';
        if (unit === 'percent') return (value * 100).toFixed(1) + '%';
        return unit === 'decimal' ? value.toFixed(2) : String(value);
    }

    // Narrow screens: long names in two lines, so that they are not cut
    function wrapLabel(label) {
        if (label.length <= NARROW_LABEL) return label;
        var space = label.lastIndexOf(' ', NARROW_LABEL);
        return space > 0 ? [label.slice(0, space), label.slice(space + 1)] : label;
    }

    // Writes the value at the end of each horizontal bar
    var barValues = {
        id: 'barValues',
        afterDatasetsDraw: function (chart, args, options) {
            if (!options.unit) return;
            var ctx = chart.ctx;
            ctx.save();
            ctx.font = '12px "Helvetica Neue", sans-serif';
            ctx.fillStyle = color('--dash-text');
            ctx.textBaseline = 'middle';
            chart.getDatasetMeta(0).data.forEach(function (bar, i) {
                var value = chart.data.datasets[0].data[i];
                var x = value === null ? chart.chartArea.left : bar.x;
                ctx.fillText(format(value, options.unit), x + 6, bar.y);
            });
            ctx.restore();
        }
    };

    Object.keys(charts).forEach(function (id) {
        var data = charts[id];
        var horizontal = data.kind === 'bar';
        var valueAxis = {
            beginAtZero: true,
            grid: {color: color('--dash-grid'), drawBorder: false},
            title: {display: true, text: data.axis},
            ticks: {
                maxTicksLimit: 6,
                precision: data.unit === 'count' ? 0 : undefined,
                callback: function (value) {
                    return data.unit === 'percent' ? Math.round(value * 1000) / 10 + '%' : value;
                }
            }
        };
        if (data.unit === 'decimal') valueAxis.max = 1;
        var labelAxis = {
            grid: {display: false},
            title: {display: Boolean(data.category), text: data.category},
            ticks: {
                autoSkip: !horizontal,
                maxRotation: 0,
                callback: function (value) {
                    var label = String(this.getLabelForValue(value));
                    return horizontal && this.chart.width < NARROW_WIDTH ? wrapLabel(label) : label;
                }
            }
        };

        new Chart(document.getElementById('chart-' + id), {
            type: 'bar',
            data: {
                labels: data.labels,
                datasets: [{
                    data: data.values,
                    backgroundColor: color('--dash-series'),
                    hoverBackgroundColor: color('--dash-series-hover'),
                    maxBarThickness: 22,
                    borderRadius: 4
                }]
            },
            options: {
                indexAxis: horizontal ? 'y' : 'x',
                maintainAspectRatio: false,
                animation: false,
                layout: {padding: {right: horizontal ? 52 : 0}},
                // the tooltip appears in all the row or column, not only over the bar
                interaction: {mode: 'index', axis: horizontal ? 'y' : 'x', intersect: false},
                scales: horizontal ? {x: valueAxis, y: labelAxis} : {x: labelAxis, y: valueAxis},
                plugins: {
                    legend: {display: false},  // there is only one series: the title says what it is
                    barValues: {unit: horizontal ? data.unit : null},
                    tooltip: {
                        displayColors: false,
                        callbacks: {
                            title: function (items) {
                                var label = String(data.fullLabels[items[0].dataIndex]);
                                return data.category === 'Position' ? 'Position ' + label : label;
                            },
                            label: function (item) {
                                return data.axis + ': ' + format(item.raw, data.unit);
                            }
                        }
                    }
                }
            },
            plugins: [barValues]
        });
    });
})();
