// Sends to the server what it cannot see: dwell time, reloads and clicks on the
// original website from the results. The last product opened is kept in sessionStorage
// (one per tab) until the visitor comes back to the results.
(function () {
    var PENDING_KEY = 'irwa_pending_click';
    var SEEN_KEY = 'irwa_seen_clicks';
    var details = document.getElementById('track-details');
    var results = document.getElementById('track-results');

    function read(key) {
        try { return JSON.parse(sessionStorage.getItem(key)); } catch (e) { return null; }
    }
    function write(key, value) {
        // storage can be blocked by the browser: then there is no dwell time, but the page works
        try { sessionStorage.setItem(key, JSON.stringify(value)); return true; } catch (e) { return false; }
    }
    function remove(key) {
        try { sessionStorage.removeItem(key); } catch (e) { /* not available */ }
    }
    function send(url, data) {
        // sendBeacon also works while the page is closing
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
        // The ranking selector loads the page again with ?algo=, which product links never have
        var rankingChanged = new URLSearchParams(window.location.search).has('algo');
        var loadedAgain = rankingChanged ||
            (navigation && (navigation.type === 'reload' || navigation.type === 'back_forward'));
        var isNewId = seen.indexOf(id) === -1;

        // The browser is showing its saved copy of the page: this click was already processed
        if (!isNewId) return;
        var saved = write(SEEN_KEY, seen.concat(id).slice(-100));
        // Without storage, Back and Forward can show a saved copy of the page and we cannot know it.
        // It is better to keep a repeated click than to remove a real one.
        if (!saved && navigation && navigation.type === 'back_forward') return;

        // The page was loaded again: remove the repeated click and keep measuring the original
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
    // pageshow also runs when Back shows a saved copy of the page without asking the server
    function trackReturn(event) {
        var pending = read(PENDING_KEY);
        if (!pending) return;
        remove(PENDING_KEY);
        if (!results || !pending.rootSearchId ||
            results.dataset.rootSearchId !== pending.rootSearchId) return;  // not the same results
        // For a page loaded now, use the start of the navigation: the results can take some
        // seconds because of the RAG, and that time was not spent on the product.
        var returned = event.persisted ? Date.now() : performance.timeOrigin;
        var dwell = Math.round(returned - pending.start);
        if (dwell >= 0) sendClick(pending.clickId, 'dwell', {dwell_ms: dwell});
    }

    if (details) trackDetails(); else window.addEventListener('pageshow', trackReturn);
})();
