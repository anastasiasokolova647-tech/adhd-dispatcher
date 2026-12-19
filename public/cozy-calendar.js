(() => {
  function dateKey(date) {
    const pad = value => String(value).padStart(2, '0');
    return pad(date.getMonth() + 1) + '-' + pad(date.getDate());
  }

  function untilMidnight(date) {
    const midnight = new Date(date);
    midnight.setHours(24, 0, 0, 0);
    return midnight - date;
  }

  if (typeof module !== 'undefined') module.exports = { dateKey, untilMidnight };
  else window.cozyCalendar = { dateKey, untilMidnight };
})();
