// Records where the sun stands by Autark's page of Shadow Accrual Maps, in New
// York and in Sydney.
//
//     node record.mjs <a checkout of urban-toolkit/autark, with its node_modules>
//
// It runs the page's usecases/src/shadows/src/solar.ts unchanged, read from git at
// commit 12fb678011d, so what the checkout has on disk does not matter:
// buildDailySampleInstants gives the middle of each step of each day, and
// solarPosition the sun's azimuth from true north and its elevation then. Its
// node_modules give suncalc, at the version that commit's package-lock.json names.
//
// It writes page_suns.json beside itself: for each period the page's settings and,
// for each day, the middle of its first step, the azimuth of every step and the
// elevation of every step, in degrees. test_shade_package.py holds Sun Steps to
// it. SOURCE.json says when it was recorded.

import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync } from 'node:fs';
import { registerHooks, stripTypeScriptTypes } from 'node:module';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const COMMIT = '12fb678011d';
const SOLAR = 'usecases/src/shadows/src/solar.ts';
const SUNCALC = '2.1.4';

const checkout = path.resolve(process.argv[2] ?? '.');
const held = JSON.parse(readFileSync(path.join(checkout, 'node_modules/suncalc/package.json'), 'utf8')).version;
if (held !== SUNCALC) throw new Error(`The checkout holds suncalc ${held}, and the commit pins ${SUNCALC}.`);

const AUTARK = 'autark:/';
registerHooks({
  resolve(specifier, context, next) {
    if (specifier.startsWith(AUTARK)) return { url: specifier, shortCircuit: true };
    if (!context.parentURL?.startsWith(AUTARK)) return next(specifier, context);
    return next(specifier, { ...context, parentURL: pathToFileURL(path.join(checkout, 'package.json')).href });
  },
  load(url, context, next) {
    if (!url.startsWith(AUTARK)) return next(url, context);
    const file = url.slice(AUTARK.length);
    const source = execFileSync('git', ['-C', checkout, 'show', `${COMMIT}:${file}`], { encoding: 'utf8' });
    return { format: 'module', source: stripTypeScriptTypes(source), shortCircuit: true };
  },
});
const { buildDailySampleInstants, solarPosition } = await import(`${AUTARK}${SOLAR}`);

/** The two places of the page's recorded runs. */
const PLACES = {
  'New York': { latitude: 40.7831, longitude: -73.9712, time_zone: 'America/New_York' },
  Sydney: { latitude: -33.87, longitude: 151.21, time_zone: 'Australia/Sydney' },
};
const wholeDay = (first_day) => ({ first_day, days: 1, start: '00:00', length: 24, step: 60 });
const months = Array.from({ length: 12 }, (_, month) => wholeDay(`2024-${String(month + 1).padStart(2, '0')}-21`));
/** For each place: the June solstice the page was run for, 90 days across a change of the clocks, a whole day of each
 *  month, night included, and the two days on which the clocks change. */
const PERIODS = {
  'New York': [
    { first_day: '2024-06-21', days: 1, start: '13:00', length: 4, step: 15 },
    { first_day: '2024-12-21', days: 90, start: '08:00', length: 8, step: 60 },
    ...months, wholeDay('2024-03-10'), wholeDay('2024-11-03'),
  ],
  Sydney: [
    { first_day: '2024-06-21', days: 1, start: '10:00', length: 4, step: 15 },
    { first_day: '2024-09-22', days: 90, start: '08:00', length: 8, step: 60 },
    ...months, wholeDay('2024-04-07'), wholeDay('2024-10-06'),
  ],
};

const to = (number) => Math.round(number * 1e4) / 1e4;
const recorded = [];
for (const [place, periods] of Object.entries(PERIODS)) {
  const { latitude, longitude, time_zone } = PLACES[place];
  for (const period of periods) {
    const { first_day, start, length, days, step } = period;
    const suns = buildDailySampleInstants(`${first_day}T${start}`, length, days, step, time_zone).map((day) => {
      const at = day.map((iso) => solarPosition(iso, latitude, longitude));
      day.forEach((iso, k) => {
        if (Date.parse(iso) - Date.parse(day[0]) !== k * step * 60_000) throw new Error(`${iso} is no even step`);
      });
      return [day[0].replace('.000Z', 'Z'), at.map((sun) => to(sun.azimuthDegrees)), at.map((sun) => to(sun.elevationDegrees))];
    });
    recorded.push({ place, ...period, suns });
  }
}
const lines = recorded.map((period) => JSON.stringify(period)).join(',\n');
writeFileSync(new URL('page_suns.json', import.meta.url), `{"places": ${JSON.stringify(PLACES)},\n"periods": [\n${lines}\n]}\n`);
const steps = recorded.reduce((sum, { suns }) => sum + suns.reduce((held, [, azimuths]) => held + azimuths.length, 0), 0);
console.log(`Recorded ${steps} steps of ${recorded.length} periods.`);
