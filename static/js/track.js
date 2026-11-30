// Sends what the server cannot see: dwell time, reloads and original website clicks.
// The last opened product is kept in sessionStorage (per tab) until returning to the results.
(function () {
    var PENDING_KEY = 'irwa_pending_click';
    var SEEN_KEY = 'irwa_seen_clicks';
    var details = document.getElementById('track-details');
    var results = document.getElementById('track-results');

    function read(key) {
        try { return JSON.parse(sessionStorage.getItem(key)); } catch (e) { return null; }
    }
    function write(key, value) {
        // storage may be blocked: no dwell time, the page still works
        try { sessionStorage.setItem(key, JSON.stringify(value)); return true; } catch (e) { return false; }
    }
    function remove(key) {
        try { sessionStorage.removeItem(key); } catch (e) { /* not available */ }
    }
    function send(url, data) {
        // works while the page is closing
        navigator.sendBeacon(url, new Blob([JSON.stringify(data)], {type: 'application/json'}));
    }
    function sendClick(clickId, action, data) {
        send('/track/click/' + encodeURIComponent(clickId) + '/' + action, data);
    }

    // ---------- original website links ----------
    function trackOriginalWebsite(event) {
        if (event.type === 'auxclick' && event.button !== 1) return;  // only the middle button
        var link = event.target.closest('a[data-original-website]');
        if (!link) return;
        send('/track/original-website', {
            pid: link.dataset.pid,
            search_id: link.dataset.searchId || null
        });
    }
    document.addEventListener('click', trackOriginalWebsite);
    document.addEventListener('auxclick', trackOriginalWebsite);

    // ---------- details page ----------
    function trackDetails() {
        var id = details.dataset.clickId;
        var pid = details.dataset.pid;
        var seen = read(SEEN_KEY) || [];
        var pending = read(PENDING_KEY);
        var navigation = performance.getEntriesByType('navigation')[0];
        // ?algo= means the ranking selector reloaded the page
        var rankingChanged = new URLSearchParams(window.location.search).has('algo');
        var loadedAgain = rankingChanged ||
            (navigation && (navigation.type === 'reload' || navigation.type === 'back_forward'));
        var isNewId = seen.indexOf(id) === -1;

        // cached copy of the page: click already processed
        if (!isNewId) return;
        var saved = write(SEEN_KEY, seen.concat(id).slice(-100));
        // without storage we cannot detect cached copies: better a repeated click than a lost one
        if (!saved && navigation && navigation.type === 'back_forward') return;

        // reload: remove the repeated click, keep the original
        if (loadedAgain) {
            sendClick(id, 'reload', {});
            if (pending && pending.pid !== pid) remove(PENDING_KEY);
            return;
        }
        write(PENDING_KEY, {
            clickId: id,
            pid: pid,
            rootSearchId: details.dataset.rootSearchId,
            start: performance.timeOrigin  // the moment of the click, before the page loaded
        });
    }

    // ---------- the other pages ----------
    // pageshow also runs for cached pages shown by Back
    function trackReturn(event) {
        var pending = read(PENDING_KEY);
        if (!pending) return;
        remove(PENDING_KEY);
        if (!results || !pending.rootSearchId ||
            results.dataset.rootSearchId !== pending.rootSearchId) return;  // not the same results
        // new page load: use the navigation start (RAG time is not spent on the product)
        var returned = event.persisted ? Date.now() : performance.timeOrigin;
        var dwell = Math.round(returned - pending.start);
        if (dwell >= 0) sendClick(pending.clickId, 'dwell', {dwell_ms: dwell});
    }

    if (details) trackDetails(); else window.addEventListener('pageshow', trackReturn);
})();
