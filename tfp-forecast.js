(() => {
  // Match the report's exact decimals and captured fractions, including recurring results.
  function parse(text) {
    if (text.includes('/')) return text.split('/').map(BigInt);
    const [whole, fraction = ''] = text.split('.');
    return [BigInt(whole + fraction), 10n ** BigInt(fraction.length)];
  }
  function add([a,b], [c,d]) { return [a*d + b*c, b*d]; }
  function subtract([a,b], [c,d]) { return [a*d - b*c, b*d]; }
  function multiply([a,b], [c,d]) { return [a*c, b*d]; }
  function exact([n,d]) {
    const sign = n < 0n ? '-' : '';
    if (n < 0n) n = -n;
    let a = n, b = d;
    while (b) [a,b] = [b,a%b];
    n /= a;
    d /= a;
    let rest = d, places = 0;
    while (rest % 2n === 0n || rest % 5n === 0n) {
      if (rest % 2n === 0n) rest /= 2n;
      if (rest % 5n === 0n) rest /= 5n;
      places++;
    }
    if (rest !== 1n) return sign + n + '/' + d;
    if (!places) return sign + n;
    const digits = String(n * 10n ** BigInt(places) / d).padStart(places + 1, '0');
    return sign + digits.slice(0, -places) + '.' + digits.slice(-places);
  }

  const panel = document.getElementById('tfpExperiment');
  const fields = panel.querySelectorAll('input');
  const output = panel.querySelector('output');
  const {baseline, entitlement, rate, currency} = panel.dataset;
  function update() {
    // Replace only forecast contributions in the complete baseline.
    let total = parse(baseline), valid = true;
    for (const field of fields) {
      const ok = field.value.length <= 128 && /^[0-9]+(?:\.[0-9]+)?$/.test(field.value);
      field.setAttribute('aria-invalid', String(!ok));
      const cell = field.closest('tr').lastElementChild;
      if (!ok) {
        valid = false;
        cell.textContent = '—';
        continue;
      }
      const original = parse(field.dataset.msu);
      const revised = multiply(multiply(original, parse(field.value)), [1n,100n]);
      cell.textContent = exact(revised);
      total = add(total, subtract(revised, original));
    }
    if (!valid) {
      output.textContent = 'Enter a nonnegative decimal percentage in each field (up to 128 characters).';
      return;
    }
    let result = 'Experimental year: ' + exact(total) + ' MSU.';
    if (entitlement !== undefined) {
      const difference = subtract(total, parse(entitlement));
      result += ' Over/under entitlement: ' + exact(difference) + ' MSU.';
      if (rate !== undefined) {
        const charge = difference[0] > 0n ? exact(multiply(difference, parse(rate))) : '0';
        result += ' Illustrative annual overage: ' + charge + ' ' + currency + '.';
      }
    } else {
      result += ' Annual entitlement unavailable.';
    }
    output.textContent = result;
  }
  panel.addEventListener('input', update);
  panel.querySelector('button').addEventListener('click', () => {
    for (const field of fields) field.value = field.defaultValue;
    update();
  });
  update();
})();
