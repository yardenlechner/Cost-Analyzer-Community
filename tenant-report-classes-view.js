(() => {
  const data = JSON.parse(document.getElementById('tenant-source').textContent);
  const panel = document.getElementById('tenant-report-classes');
  const lpars = document.getElementById('product-ranking');
  const choices = document.getElementById('tenant-class');
  const button = document.getElementById('tenant-csv');
  const domRows = [...panel.querySelectorAll('tbody tr')];
  const numerics = new Set(data.numerics);
  let visible = [];
  function refresh() {
    const chosen = new Set([...lpars.querySelectorAll('input:checked')].map(input => input.value));
    visible = [];
    data.rows.forEach((row,i) => {
      const shown = chosen.has(row.lpar) && (!choices.value || !row.tenant_class || row.tenant_class === choices.value);
      domRows[i].hidden = !shown;
      if (shown) visible.push(row);
    });
    button.disabled = !visible.length;
    document.getElementById('tenant-row-count').textContent = 'Showing ' + visible.length + ' evidence rows.';
  }
  function literal(value,key) {
    if (value == null) return '';
    let text = key === 'issues' ? value.join('|') : String(value);
    if (!numerics.has(key) && /^(?:[\t\r\n]|\s*[=+@-])/.test(text)) text = "'" + text;
    return '"' + text.replaceAll('"','""') + '"';
  }
  button.addEventListener('click', () => {
    const body = [data.columns.map(column => literal(column,'heading')).join(','),
                  ...visible.map(row => data.columns.map(column => literal(row[column],column)).join(','))];
    const href = URL.createObjectURL(new Blob(['\uFEFF',body.join('\n')+'\n'],{type:'text/csv;charset=utf-8'}));
    const link = document.createElement('a');
    link.href = href;
    link.download = data.filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(href),0);
  });
  lpars.addEventListener('change',refresh);
  choices.addEventListener('change',refresh);
  refresh();
})();
