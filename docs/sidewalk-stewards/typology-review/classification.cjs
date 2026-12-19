// The private tile index extends the chart's extent independently of the
// audit queue. Package only the fields the chart and candidate cards use.
function classification(table, manifest, measurements, report, validId) {
  if (!report || table?.runId !== manifest.baselineRunId || table.packet !== manifest.packet ||
      table.snapshot !== report.snapshot ||
      !Array.isArray(table.tiles) || !table.tiles.length || !Array.isArray(report.candidates)) {
    throw Error('Supply the tile classifications and agent report for this packet and baseline.');
  }
  const cases = new Map();
  const tiles = new Set();
  const counts = new Map(report.candidates.map(({id}) => [id, {matches: new Set(), flags: []}]));
  const hasFlags = table.tiles.some(row => Object.hasOwn(row, 'flaggedCandidateIds'));
  const rows = table.tiles.map(row => {
    const {caseId, tileId, sidewalkPixels, uncertainPixels, assessable, candidateIds, flaggedCandidateIds} = row;
    const minimum = assessable ? 0 : -1;
    if (!validId(caseId) || cases.has(caseId) || typeof tileId !== 'string' ||
        !/^[1-9]\d{0,5}_[1-9]\d{0,5}$/.test(tileId) ||
        tileId.split('_').some(part => +part >= 2**19 - 1) || tiles.has(tileId) ||
        typeof assessable !== 'boolean' || ![sidewalkPixels, uncertainPixels].every(n =>
          Number.isInteger(n) && n >= minimum && n <= 65536) ||
        !Array.isArray(candidateIds) || (!assessable && candidateIds.length) ||
        new Set(candidateIds).size !== candidateIds.length || candidateIds.some(id => !counts.has(id)) ||
        (hasFlags && (!Array.isArray(flaggedCandidateIds) ||
          new Set(flaggedCandidateIds).size !== flaggedCandidateIds.length ||
          flaggedCandidateIds.some(id => !candidateIds.includes(id))))) {
      throw Error('Invalid or duplicate classified tile, measurement or membership at ' + caseId);
    }
    tiles.add(tileId);
    cases.set(caseId, row);
    for (const id of candidateIds) counts.get(id).matches.add(caseId);
    for (const id of flaggedCandidateIds ?? []) counts.get(id).flags.push(caseId);
    return {id:caseId, tileId:'19/' + tileId.replace('_','/'), sidewalkPixels, uncertainPixels, assessable};
  });
  for (const record of measurements.cases) {
    const row = cases.get(record.caseId);
    if (!row || row.tileId !== record.tileId || row.uncertainPixels !== record.uncertainPixels ||
        ('anchorPixel' in row && JSON.stringify(row.anchorPixel) !== JSON.stringify(manifest.cases[record.caseId]?.anchorPixel)) ||
        ('sidewalkPixels' in record && row.sidewalkPixels !== record.sidewalkPixels)) {
      throw Error('Tile classifications disagree with the audit evidence for ' + record.caseId);
    }
  }
  for (const {id, caseIds} of report.candidates) {
    const {matches} = counts.get(id);
    if (!Array.isArray(caseIds) || caseIds.length !== matches.size ||
        new Set(caseIds).size !== matches.size || caseIds.some(key => !matches.has(key))) {
      throw Error('Tile classifications disagree with the agent report for ' + id);
    }
  }
  return {rows, flaggedIds: id => hasFlags ? counts.get(id).flags : undefined};
}

module.exports = {classification};
