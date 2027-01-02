/**
 * The /projects chrome, now built in the shape of the catalog browse pages:
 * a category rail for filtering, a card area, and a detail drawer.
 *
 * The old dark-bar "Catalog" button is gone (the section links replaced it),
 * and Playwright waits on the Projects link rather than a heading
 * (wait_for_projects_page in backend/tests/test_frontend/utils/auth.py), so that
 * link's accessible name matters.
 */
// ProjectsList toasts the outcome of a delete (#221), and the real
// provider is not mounted in these tests. Same stub the other page and drawer
// suites use.
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));

import fs from 'fs';
import path from 'path';
import React from 'react';
import { render, act, screen, fireEvent, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

/** One of Curio's, then the account's own, each as the server lists it. */
const PROJECTS = [
  {
    id: 'p1',
    name: 'Air quality',
    slug: 'air-quality',
    description: 'Sensor readings',
    thumbnail_accent: 'sky',
    spec_revision: 4,
    owner: 'curio',
    last_opened_at: null,
    created_at: '2026-01-01T10:00:00Z',
    updated_at: '2026-02-02T10:00:00Z',
    graph_preview: { nodes: [{ id: 'a', type: 't', x: 0, y: 0 }], edges: [] },
    categories: {
      source: 'example',
      auto: { tags: ['Vega-Lite'], data_type: ['Tables'] },
      hand: { city: ['Chicago'], topic: ['Sensors'] },
    },
  },
  {
    id: 'p2',
    name: 'Bike lanes',
    slug: 'bike-lanes',
    description: null,
    thumbnail_accent: 'mint',
    spec_revision: 1,
    owner: 'you',
    last_opened_at: null,
    created_at: '2026-01-05T10:00:00Z',
    updated_at: '2026-01-06T10:00:00Z',
    graph_preview: null,
    categories: { source: null, auto: { tags: ['Autark'], data_type: [] }, hand: {} },
  },
];

/** The first as the account's own, a copy of it for one: no source of Curio's. */
const MINE = {
  ...PROJECTS[0],
  owner: 'you',
  last_opened_at: '2026-02-01T10:00:00Z',
  categories: { ...PROJECTS[0].categories, source: null },
};

const mockUpdate = jest.fn();

const mockList = jest.fn();

jest.mock('../../providers/UserProvider', () => ({
  useUserContext: () => ({ user: { name: 'Test User' }, signout: jest.fn(), enableUserAuth: true }),
}));
jest.mock('../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
jest.mock('../../api/projectsApi', () => ({
  projectsApi: {
    list: (...args: unknown[]) => mockList(...args),
    update: (...args: unknown[]) => mockUpdate(...args),
    duplicate: jest.fn(),
    delete: jest.fn(),
    create: jest.fn(),
  },
}));
jest.mock('../../NotebookConvertor', () => ({ notebookToTrill: jest.fn() }));
jest.mock('../../components/DataflowThumbnail', () => ({ __esModule: true, default: () => null }));
jest.mock('../../components/VersionBadge', () => ({ __esModule: true, default: () => null }));

import ProjectsList from '../../pages/projects/ProjectsList';

function stubProjects(rows: unknown[]) {
  mockList.mockImplementation(() => Promise.resolve(rows));
}

async function renderPage() {
  let utils: ReturnType<typeof render>;
  await act(async () => {
    utils = render(
      <MemoryRouter initialEntries={['/projects']}>
        <ProjectsList />
      </MemoryRouter>
    );
  });
  return utils!;
}

beforeEach(() => {
  mockList.mockReset();
  mockUpdate.mockReset();
  mockUpdate.mockResolvedValue({});
  stubProjects(PROJECTS);
});

describe('projects page chrome', () => {
  test('the top bar keeps only API Settings, with no Catalog button', async () => {
    const { getByRole, queryByRole } = await renderPage();

    // A section page links to the settings page.
    expect(getByRole('link', { name: 'API Settings' }).getAttribute('href')).toBe('/settings');
    expect(queryByRole('button', { name: /catalog/i })).toBeNull();
  });

  test('the section links sit in the top bar, above the page', async () => {
    const { getByRole } = await renderPage();

    const nav = getByRole('navigation', { name: 'Main sections' });
    // In the dark bar itself, not in a band of tabs under it.
    expect(nav.closest('header[data-curio-menu-bar="true"]')).not.toBeNull();
    expect(Array.from(nav.querySelectorAll('a')).map((a) => a.getAttribute('aria-label'))).toEqual([
      'Projects',
      'Node Catalog',
      'Data Catalog',
      'Agent Catalog',
      'Skill Catalog',
      'Discovery Catalog',
      'Model Catalog',
      'Scenario Catalog',
    ]);
  });

  test('exactly one link is named Projects, so the e2e locator is unambiguous', async () => {
    await renderPage();

    // wait_for_projects_page uses get_by_role("link", name="Projects",
    // exact=True); a second such link would be a strict-mode violation. The
    // logo link is safe: its accessible name comes from the img alt, "Curio".
    expect(screen.getAllByRole('link', { name: 'Projects' })).toHaveLength(1);
    expect(screen.getByRole('link', { name: 'Curio' })).toBeTruthy();
  });

  test('the projects actions and sign-out testid survive the header swap', async () => {
    const { getByRole, getByPlaceholderText, getByTestId } = await renderPage();

    expect(getByPlaceholderText('Search projects…')).toBeTruthy();
    expect(getByRole('button', { name: 'Import Jupyter notebook' })).toBeTruthy();
    expect(getByRole('button', { name: '+ New Dataflow' })).toBeTruthy();
    // backend/tests/test_frontend/test_auth_flow.py clicks this testid.
    expect(getByTestId('signout-button')).toBeTruthy();
  });
});

describe('projects filtering', () => {
  const rail = () => within(screen.getByRole('complementary', { name: 'Filter dataflows' }));
  const railButton = (name: string) => rail().getByRole('button', { name: new RegExp('^' + name) });
  const cardIds = (container: HTMLElement) =>
    Array.from(container.querySelectorAll('[data-project-id]')).map((c) =>
      c.getAttribute('data-project-id'),
    );

  test('the rail lists each section with counts, from one request', async () => {
    await renderPage();

    expect(railButton('All dataflows').textContent).toBe('All dataflows2');
    expect(railButton('Curio').textContent).toBe('Curio1');
    expect(railButton('Test User').textContent).toBe('Test User (you)1');
    const labels = Array.from(
      screen.getByRole('complementary', { name: 'Filter dataflows' }).querySelectorAll('.railLabel'),
    ).map((l) => l.textContent);
    // Sections with nothing in them are left out: no dataflow has a complexity.
    expect(labels).toEqual(['By user', 'By source', 'Tags', 'Data type', 'City', 'Topic']);
    expect(railButton('Examples').textContent).toBe('Examples1');
    expect(railButton('Autark').textContent).toBe('Autark1');
    expect(railButton('Sensors').textContent).toBe('Sensors1');
    // #286 removed a second, identical request; the rail needs none either.
    expect(mockList).toHaveBeenCalledTimes(1);
    expect(mockList.mock.calls[0][0]).not.toHaveProperty('scope');
  });

  test('an entry filters the cards, and the counts follow it', async () => {
    const { container } = await renderPage();

    await act(async () => {
      fireEvent.click(railButton('Autark'));
    });
    expect(cardIds(container)).toEqual(['p2']);
    // p1 is the only dataflow with a topic, and it is filtered out.
    expect(rail().queryByRole('button', { name: /^Sensors/ })).toBeNull();

    // Clicking the active entry clears it.
    await act(async () => {
      fireEvent.click(railButton('Autark'));
    });
    expect(cardIds(container)).toEqual(['p1', 'p2']);
  });

  test('sections combine, and All dataflows clears them', async () => {
    const { container } = await renderPage();

    await act(async () => {
      fireEvent.click(railButton('Vega-Lite'));
    });
    expect(cardIds(container)).toEqual(['p1']);
    // The account stays on the rail with a count of 0; p1 is Curio's.
    expect(railButton('Test User').textContent).toBe('Test User (you)0');
    await act(async () => {
      fireEvent.click(railButton('Test User'));
    });
    expect(screen.getByText('No dataflows match the current filters.')).toBeTruthy();

    await act(async () => {
      fireEvent.click(railButton('All dataflows'));
    });
    expect(cardIds(container)).toEqual(['p1', 'p2']);
  });

  test('search finds a category as well as a name', async () => {
    const { getByPlaceholderText, container } = await renderPage();

    await act(async () => {
      fireEvent.change(getByPlaceholderText('Search projects…'), { target: { value: 'vega' } });
    });

    expect(cardIds(container)).toEqual(['p1']);
  });

  test('a card shows where it came from and its topic', async () => {
    const { container } = await renderPage();

    const card = container.querySelector('[data-project-id="p1"]') as HTMLElement;
    const chips = Array.from(card.querySelectorAll('[data-curio-tag-chip]')).map((c) => c.textContent);
    expect(chips).toEqual(['Examples', 'Sensors']);
  });

  // #231: the filter used the raw input value as the needle, so a name pasted with
  // a trailing space matched nothing. Every search of the page now reads the
  // words of a query (contracts/textMatch.ts), and no space around them.
  test('a padded query still matches, and whitespace alone is not a filter', async () => {
    const { getByPlaceholderText } = await renderPage();

    await act(async () => {
      fireEvent.change(getByPlaceholderText('Search projects…'), {
        target: { value: '  Bike lanes  ' },
      });
    });

    // getAllByText, not getByText: the selected project is rendered twice - once
    // as a card and once in the detail drawer beside it (see the assertion at
    // 'the drawer opens on the first project' above).
    expect(screen.getAllByText('Bike lanes').length).toBeGreaterThan(0);
    expect(screen.queryByText('Air quality')).toBeNull();

    // A box holding only spaces is an empty query, not one that matches nothing -
    // otherwise the second half of the fix (the empty-state copy) would still tell
    // the user their projects had been filtered out.
    await act(async () => {
      fireEvent.change(getByPlaceholderText('Search projects…'), {
        target: { value: '   ' },
      });
    });

    expect(screen.getAllByText('Bike lanes').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Air quality').length).toBeGreaterThan(0);
    expect(screen.queryByText('No projects match that search.')).toBeNull();
  });

  test('a dataflow is found by words in any order, of its name and its categories', async () => {
    const { getByPlaceholderText } = await renderPage();

    await act(async () => {
      fireEvent.change(getByPlaceholderText('Search projects…'), {
        target: { value: 'chicago quality air' },
      });
    });

    expect(screen.getAllByText('Air quality').length).toBeGreaterThan(0);
    expect(screen.queryByText('Bike lanes')).toBeNull();
  });

  test('an empty account shows the empty state and no card area', async () => {
    stubProjects([]);
    const { container } = await renderPage();

    expect(screen.getByText('No projects yet. Create a new dataflow!')).toBeTruthy();
    expect(container.querySelector('[data-curio-projects-scroll="true"]')).toBeNull();
  });

  test('a search that matches nothing says so, without blaming a filter', async () => {
    const { getByPlaceholderText, container } = await renderPage();

    await act(async () => {
      fireEvent.change(getByPlaceholderText('Search projects…'), {
        target: { value: 'nothing-matches-this' },
      });
    });

    expect(screen.getByText('No projects match that search.')).toBeTruthy();
    expect(container.querySelector('[data-curio-projects-scroll="true"]')).toBeNull();
  });
});

describe('project card selection', () => {
  const read = (rel: string) =>
    fs.readFileSync(path.resolve(__dirname, '../../pages', rel), 'utf8');
  /** The declarations of one rule, found textually, so there is no escaping to get wrong. */
  const ruleBody = (css: string, selector: string) => {
    const start = css.indexOf('.' + selector + ' {');
    expect(start).toBeGreaterThan(-1);
    return css.slice(start, css.indexOf('}', start));
  };
  const boxShadow = (css: string, selector: string) => {
    const declaration = ruleBody(css, selector)
      .split(';')
      .find((d) => d.includes('box-shadow'));
    expect(declaration).toBeDefined();
    // The two stylesheets space rgba() differently; only the values matter.
    return (declaration as string).split('box-shadow:')[1].split(' ').join('');
  };

  test('only the selected card is marked, by the card itself', async () => {
    const { container } = await renderPage();

    const card = (id: string) =>
      container.querySelector('[data-project-id="' + id + '"]') as HTMLElement;

    expect(card('p1')).toHaveClass('cardActive');
    expect(card('p2')).not.toHaveClass('cardActive');
    // The corner dot was a second, redundant selection marker; the accented
    // border and lift are the only indicator now, on all three browse tabs.
    expect(container.querySelector('.selectedDot')).toBeNull();
  });

  test('the selected card lifts by the same shadow as a selected catalog card', () => {
    // The reported mismatch: projects used a flat dark ring while the catalog
    // raises the card and tints its border with the item's own accent.
    expect(boxShadow(read('projects/ProjectsBrowseLayout.module.css'), 'cardActive')).toBe(
      boxShadow(read('catalog/CatalogBrowseLayout.module.css'), 'cardActive')
    );
  });

  test('every dataflow card carries the same colour, whatever its accent', async () => {
    // A dataflow's categories are many and show as chips, so a card colour
    // cannot mean anything. The catalog pages key a card's colour to one thing
    // (a dataset's format, a package's node category); this page used to key it to
    // `thumbnail_accent`, which is set by nothing and read as noise beside
    // them. p1 is "sky" and p2 is "peach" in the fixture; neither reaches the
    // DOM.
    const { container } = await renderPage();

    for (const id of ['p1', 'p2']) {
      const card = container.querySelector('[data-project-id="' + id + '"]') as HTMLElement;
      expect(card.style.getPropertyValue('--projectAccent')).toBe('');
      expect(card.getAttribute('style')).toBeNull();
    }

    const layout = read('projects/ProjectsBrowseLayout.module.css');
    expect(ruleBody(layout, 'cardActive')).toContain(
      'border-color: var(--curio-kind-dataflow-fg)'
    );
    expect(ruleBody(layout, 'cardStrip')).toContain('background: var(--curio-kind-dataflow-fg)');
  });

  test('the header carries the same chrome as the catalog browse pages', async () => {
    // The three browse pages are peers, so /projects grows the kind icon and
    // the sort select that both catalogs already had.
    const { container, getByRole } = await renderPage();

    expect(container.querySelector('.titleRow .kindIcon')).not.toBeNull();
    expect(getByRole('combobox', { name: 'Sort projects' })).toBeTruthy();
  });

  test('no browse page carries a scope chip beside its search box', () => {
    // Removed on all three at once: the chip restated the page you were
    // already on, and the class is gone so it cannot come back on one page
    // only.
    expect(read('catalog/CatalogBrowseLayout.module.css')).not.toContain('.hubStatusChip');
    for (const page of [
      'projects/ProjectsList.tsx',
      'catalog/NodeCatalogBrowse.tsx',
      'dataCatalog/DataCatalogBrowse.tsx',
    ]) {
      expect(read(page)).not.toContain('hubStatusChip');
    }
  });
});

describe('projects detail drawer', () => {
  // On a dataflow of the account's own: Curio's offer less (projectsByUser.test.tsx).
  beforeEach(() => stubProjects([MINE, PROJECTS[1]]));

  test('the first project is selected so the drawer arrives populated', async () => {
    const { getByRole } = await renderPage();

    expect(getByRole('heading', { name: 'Air quality' })).toBeTruthy();
    expect(getByRole('button', { name: 'Open dataflow' })).toBeTruthy();
    // graph_preview carries one node and no edges; the meta row states both,
    // in the slot where the catalogs put "N nodes · packageId".
    // One node, and a count that agrees with it (#508).
    expect(screen.getByText('1 node · 0 connections')).toBeTruthy();
    expect(screen.getByText('Sensor readings')).toBeTruthy();
  });

  test('the selected name renders twice: on the card and in the drawer heading', async () => {
    const { container, getByRole } = await renderPage();

    // This duplication is deliberate, and it is why the e2e suite cannot look a
    // project up by bare text: with one project on the page, get_by_text(name)
    // matches both nodes and Playwright fails it as a strict mode violation.
    // project_card() in backend/tests/test_frontend/utils/auth.py scopes to the card
    // via the two selectors asserted here, so this test guards that contract.
    const card = container.querySelector(
      '[data-curio-projects-scroll="true"] [data-project-id="p1"]'
    ) as HTMLElement;
    expect(card).not.toBeNull();
    expect(card.textContent).toContain('Air quality');
    expect(getByRole('heading', { name: 'Air quality' })).toBeTruthy();
    expect(screen.getAllByText('Air quality').length).toBe(2);
  });

  test('the drawer is the shared catalog body, not a projects-only one', async () => {
    const { container, getByRole } = await renderPage();

    // Both catalogs render through CatalogBrowseDrawerBody; this page used to
    // hand-assemble its own markup, which is how the drawers drifted apart.
    expect(container.querySelector('.drawerKindHero')).not.toBeNull();
    expect(container.querySelector('.drawerDatasetName')).not.toBeNull();
    expect(container.querySelector('.drawerMeta')).not.toBeNull();
    expect(container.querySelector('.drawerCtas')).not.toBeNull();
    // Standard uppercase section label plus infoRow pairs, not bespoke rows.
    expect(screen.getByText('Dataflow info')).toBeTruthy();
    expect(container.querySelectorAll('.infoRow').length).toBeGreaterThan(0);
    // The primary action uses the catalog's own primary-button class.
    expect(getByRole('button', { name: 'Open dataflow' })).toHaveClass('addToPaletteBtn');
  });

  test('the header names the kind and the badges carry the revision', async () => {
    const { container } = await renderPage();

    expect(screen.getByText('Dataflow details')).toBeTruthy();
    const badges = Array.from(container.querySelectorAll('.drawerCategoryBadge')).map((b) => b.textContent);
    expect(badges).toEqual(['Yours', 'Rev 4']);
  });

  test('clicking a card moves the selection', async () => {
    const { container, getByRole } = await renderPage();

    const second = container.querySelector('[data-project-id="p2"]') as HTMLElement;
    await act(async () => {
      fireEvent.click(second);
    });

    expect(getByRole('heading', { name: 'Bike lanes' })).toBeTruthy();
  });

  test('the drawer offers Delete, and no Archive', async () => {
    // This asserted the opposite until #221: the drawer hid deletion until a
    // project was archived, while the right-click menu offered it to anything,
    // so the same project was told two different things about what could be
    // done to it. The archive step was never a safety mechanism -- the confirm
    // dialog is what makes deletion deliberate -- and it was removed outright
    // in #261. The label lost its "forever" with it.
    const { getByRole, queryByRole } = await renderPage();

    expect(getByRole('button', { name: 'Delete' })).toBeTruthy();
    expect(queryByRole('button', { name: 'Archive' })).toBeNull();
    expect(queryByRole('button', { name: 'Delete forever' })).toBeNull();
  });

  test('deleting from the drawer asks first', async () => {
    const { getByRole } = await renderPage();

    await act(async () => {
      fireEvent.click(getByRole('button', { name: 'Delete' }));
    });

    // The existing ConfirmDialog, with the retention copy it already carried.
    expect(getByRole('heading', { name: /Permanently delete/ })).toBeTruthy();
  });

  test('the drawer and the context menu offer the same actions', async () => {
    // The anti-drift assertion, and the point of the refactor: both surfaces
    // render from ``projectActions``, so they cannot disagree again.
    const { container, getByRole } = await renderPage();

    const card = container.querySelector('[data-project-id="p1"]') as HTMLElement;
    await act(async () => {
      fireEvent.contextMenu(card);
    });

    // Open is the drawer's primary action ("Open dataflow"), so compare the rest.
    // The menu is the shared `CardContextMenu` since #285, so its rows announce
    // as menu items while the drawer's announce as buttons - one of each is the
    // assertion, not two buttons.
    for (const label of ['Rename', 'Edit categories', 'Duplicate', 'Delete']) {
      expect(screen.getByRole('menuitem', { name: label })).toBeTruthy();
      expect(screen.getByRole('button', { name: label })).toBeTruthy();
    }
    expect(getByRole('button', { name: 'Open dataflow' })).toBeTruthy();
  });

  test("one of Curio's offers nothing that would change it, on either surface", async () => {
    // Curio's own account owns it: the person opens it and copies it, and
    // cannot rename it, set its categories or take it out of the list. The
    // server refuses those requests too.
    mockList.mockResolvedValue([PROJECTS[0]]);
    const { container, queryByRole, getByRole } = await renderPage();
    const changes = ['Rename', 'Edit categories', 'Duplicate', 'Delete'];

    // The drawer, open on the only card.
    for (const label of changes) expect(queryByRole('button', { name: label })).toBeNull();
    for (const label of ['Open dataflow', 'Copy to my account']) {
      expect(getByRole('button', { name: label })).toBeTruthy();
    }

    // And the right-click menu, which renders the same list.
    const card = container.querySelector('[data-project-id="p1"]') as HTMLElement;
    await act(async () => {
      fireEvent.contextMenu(card);
    });
    for (const label of changes) expect(queryByRole('menuitem', { name: label })).toBeNull();
    for (const label of ['Open dataflow', 'Copy to my account']) {
      expect(getByRole('menuitem', { name: label })).toBeTruthy();
    }
  });

  test('the drawer lists the categories, and Edit categories saves the hand-set ones', async () => {
    const { container, getByRole } = await renderPage();

    const info = Array.from(container.querySelectorAll('.infoRow')).map((r) => r.textContent);
    expect(info).toEqual(expect.arrayContaining(['SourceYour dataflow', 'CityChicago', 'TopicSensors']));

    await act(async () => {
      fireEvent.click(getByRole('button', { name: 'Edit categories' }));
    });
    const dialog = within(getByRole('dialog'));
    expect(dialog.getByRole('heading', { name: 'Categories of "Air quality"' })).toBeTruthy();
    // Read off the nodes, so not removable here either.
    expect(dialog.queryByRole('button', { name: 'Remove Vega-Lite' })).toBeNull();

    await act(async () => {
      fireEvent.click(dialog.getByRole('button', { name: 'Remove Sensors' }));
    });
    await act(async () => {
      // A field with a suggestion list is a combobox.
      fireEvent.change(dialog.getByRole('combobox', { name: 'Category name' }), {
        target: { value: 'Air' },
      });
    });
    await act(async () => {
      fireEvent.click(dialog.getByRole('button', { name: 'Add' }));
    });
    await act(async () => {
      fireEvent.click(dialog.getByRole('button', { name: 'Save' }));
    });

    // The section select starts on Topic.
    expect(mockUpdate).toHaveBeenCalledWith('p1', {
      categories: { city: ['Chicago'], topic: ['Air'] },
    });
    // The list is fetched again so the rail shows what was saved.
    expect(mockList).toHaveBeenCalledTimes(2);
  });

  test('closing the drawer collapses it', async () => {
    const { getByRole, queryByRole } = await renderPage();

    await act(async () => {
      // CatalogBrowseDrawerBody labels its close button "Close", as on both catalogs.
      fireEvent.click(getByRole('button', { name: 'Close' }));
    });

    expect(queryByRole('button', { name: 'Open dataflow' })).toBeNull();
  });

  test('a closed drawer stays closed when the list changes', async () => {
    // The test above passes by doing nothing after the click. The bug was that
    // Close and "nothing chosen yet" were the same value, so the auto-select
    // effect resurrected the drawer on the next thing that rebuilt `filtered` -
    // a keystroke, a filter, a sort, or the refetch after a rename or delete.
    // Searching is the cheapest of those to reproduce.
    const { getByRole, getByPlaceholderText, queryByRole } = await renderPage();

    await act(async () => {
      fireEvent.click(getByRole('button', { name: 'Close' }));
    });
    expect(queryByRole('button', { name: 'Open dataflow' })).toBeNull();

    await act(async () => {
      fireEvent.change(getByPlaceholderText('Search projects…'), {
        target: { value: 'Bike' },
      });
    });

    expect(queryByRole('button', { name: 'Open dataflow' })).toBeNull();
  });

  test('picking a project after closing reopens the drawer on it', async () => {
    // The other half of the contract: `null` must mean "closed", not "inert".
    const { getByRole, getByText, queryByRole } = await renderPage();

    await act(async () => {
      fireEvent.click(getByRole('button', { name: 'Close' }));
    });
    expect(queryByRole('button', { name: 'Open dataflow' })).toBeNull();

    await act(async () => {
      fireEvent.click(getByText('Bike lanes'));
    });

    expect(getByRole('button', { name: 'Open dataflow' })).toBeTruthy();
  });
});
