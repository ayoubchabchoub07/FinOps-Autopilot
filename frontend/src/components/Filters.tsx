export type Meta = {
  services: string[];
  accounts: string[];
  first_date: string | null;
  last_observed_date: string | null;
  as_of: string;
};
export type FilterState = {
  start: string;
  end: string;
  service: string;
  account: string;
};

/** One filter row shared by the pages, always placed above the charts. */
export default function Filters({
  meta,
  value,
  onChange,
  dates = true,
}: {
  meta: Meta;
  value: FilterState;
  onChange: (next: FilterState) => void;
  dates?: boolean;
}) {
  const set = (key: keyof FilterState) => (text: string) =>
    onChange({ ...value, [key]: text });
  return (
    <form className="filters" onSubmit={(event) => event.preventDefault()}>
      {dates && (
        <>
          <label>
            Du
            <input
              type="date"
              value={value.start}
              min={meta.first_date ?? undefined}
              max={value.end}
              onChange={(event) => set("start")(event.target.value)}
            />
          </label>
          <label>
            Au
            <input
              type="date"
              value={value.end}
              min={value.start}
              max={meta.as_of}
              onChange={(event) => set("end")(event.target.value)}
            />
          </label>
        </>
      )}
      <label>
        Service
        <select
          value={value.service}
          onChange={(event) => set("service")(event.target.value)}
        >
          <option value="">Tous</option>
          {meta.services.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
      </label>
      <label>
        Compte
        <select
          value={value.account}
          onChange={(event) => set("account")(event.target.value)}
        >
          <option value="">Tous</option>
          {meta.accounts.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
      </label>
    </form>
  );
}
