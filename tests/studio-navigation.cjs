/* Reach analysis panels through the same Studio controls on desktop and mobile. */
module.exports = async function openTool(page, panel) {
  const [section, action] = {
    overview: ['results'],
    analyze: ['data', 'raw'],
    costs: ['configuration', 'pricing'],
    reports: ['reports', 'exports'],
  }[panel];
  const studio = page.locator('#studio-ui');
  const more = studio.locator('[data-act="toggle"][aria-label="More"]');
  if (await more.isVisible()) await more.click();
  await studio.locator('#rail .navbtn[data-act="nav:' + section + '"]').click();
  if (panel === 'analyze' && await studio.locator('main [data-act="nav:history"]').count()) {
    await studio.locator('main [data-act="nav:history"]').click();
    if (!await studio.locator('#history-advanced').evaluate(el => el.open))
      await studio.locator('#history-advanced summary').click();
    await studio.locator('#history-once').click();
  } else if (action) await studio.locator('#studio-main .tool-nav [data-act="' + action + '"]').click();
  await page.locator('[data-panel="' + panel + '"]').waitFor();
};
