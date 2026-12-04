import { expect, test } from '@playwright/test';

test('link a Jira project, read work by owner and find an issue', async ({ page, baseURL }) => {
  await page.context().addCookies([{ name: 'psl_mock_persona', value: 'pmo_lead', url: new URL(baseURL!).origin }]);
  const id = '00000000-0000-4000-8000-000000004655';
  const issue = { reference: 'ENG-12', description: 'Check the shipment status', status: 'In progress', owner: 'Sample engineer', issue_type: 'Bug', priority: 'High', due: '2026-12-08', updated: '2026-12-04T08:30:00Z' };
  let linked = false;
  await page.route('**/api/v1/projects/' + id + '/engineering*', async (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON();
      expect(body).toEqual({ action: 'link', project: 'ENG', revision: 1 });
      linked = true;
    }
    const query = new URL(route.request().url()).searchParams.get('q');
    const matches = linked && (!query || issue.reference.includes(query));
    await route.fulfill({ json: { title: 'Sample delivery project', revision: linked ? 2 : 1, can_link: true, configured: true,
      links: linked ? [{ id: 1, key: 'ENG', name: 'Sample engineering', state: 'current', last_success: '2026-12-04T08:30:00Z' }] : [],
      total: linked ? 1 : null, to_do: linked ? 0 : null, in_progress: linked ? 1 : null, done: linked ? 0 : null, other: linked ? 0 : null,
      attention: linked ? {date:'2026-12-04', overdue:0, unassigned_open:0, by_type:[{name:'Bug',count:1}]} : null,
      people: linked ? [{ name: 'Sample engineer', total: 1, done: 0 }] : [], matching: matches ? 1 : 0, items: matches ? [issue] : [], more: false } });
  });
  await page.goto('/projects/' + id + '/engineering', { waitUntil: 'domcontentloaded' });
  await page.getByLabel('Jira project key or ID').fill('ENG');
  await page.getByRole('button', { name: 'Link project', exact: true }).click();
  await expect(page.getByText('Bug (1)')).toBeVisible();
  await expect(page.getByText('Sample engineer · 1 assigned · 0 done')).toBeVisible();
  await expect(page.getByText('ENG-12 · Check the shipment status')).toBeVisible();
  await page.getByLabel('Find issues by person, issue key, status or words').fill('ENG-99');
  await expect(page.getByText('0 matching issues')).toBeVisible();
  await page.getByLabel('Find issues by person, issue key, status or words').fill('ENG-12');
  await expect(page.getByText('1 matching issue')).toBeVisible();
  await page.screenshot({ path: test.info().outputPath('engineering-project.png'), fullPage: true });
});
