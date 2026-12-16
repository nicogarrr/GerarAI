// Date.parse normalizes some impossible dates, so verify the civil day first.
export function isValidRunDate(value: unknown): value is string {
    if (typeof value !== 'string') return false;
    const match = /^(\d{4})-(\d{2})-(\d{2})(?:T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d))?$/.exec(value);
    if (!match || match[0] !== value || !Number.isFinite(Date.parse(value))) return false;
    const [, year, month, day] = match;
    const civilDay = `${year}-${month}-${day}`;
    const utcDay = new Date(`${civilDay}T00:00:00.000Z`);
    return Number.isFinite(utcDay.getTime()) && utcDay.toISOString().slice(0, 10) === civilDay;
}
