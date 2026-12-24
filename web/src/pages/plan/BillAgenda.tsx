import type { BillOccurrence } from "../../api/recurring";
import { Money } from "../../components/Money";
import { agendaDateLabel, type DateGroup } from "./calendarGrid";
import { PriceCreepBadge } from "./PriceCreepBadge";
import { formatShortDate, frequencyLabel } from "./planFormat";

interface BillAgendaProps {
  overdue: readonly BillOccurrence[];
  groups: readonly DateGroup[];
}

// The bills under the grid: overdue bills first, then one group per due date.
export function BillAgenda({ overdue, groups }: BillAgendaProps) {
  return (
    <div className="plan-cal-agenda">
      {overdue.length > 0 ? <AgendaGroup id="bill-agenda-overdue" title="Overdue from earlier" items={overdue} showDueDate /> : null}
      {groups.map((group) => (
        <AgendaGroup
          key={group.date}
          id={`bill-agenda-${group.date}`}
          date={group.date}
          title={agendaDateLabel(group.date)}
          items={group.items}
          showDueDate={false}
        />
      ))}
    </div>
  );
}

interface AgendaGroupProps {
  id: string;
  // YYYY-MM-DD. Set on a date group, so a grid day can find its heading.
  date?: string;
  title: string;
  items: readonly BillOccurrence[];
  // Overdue bills carry their own due date, since the group has no single date.
  showDueDate: boolean;
}

function AgendaGroup({ id, date, title, items, showDueDate }: AgendaGroupProps) {
  return (
    <section className="plan-group" aria-labelledby={id}>
      <h3 id={id} className="plan-group-title" tabIndex={-1} data-agenda-day={date}>
        {title}
      </h3>
      <ul className="plan-rows">
        {items.map((item) => (
          <OccurrenceRow key={`${item.rule_id}:${item.due_date}`} item={item} showDueDate={showDueDate} />
        ))}
      </ul>
    </section>
  );
}

interface OccurrenceRowProps {
  item: BillOccurrence;
  showDueDate: boolean;
}

function OccurrenceRow({ item, showDueDate }: OccurrenceRowProps) {
  return (
    <li className="plan-bill">
      <div className="plan-bill-main">
        <span className="row-title">{item.merchant_name}</span>
        <p className="caption plan-bill-meta">
          {item.is_overdue ? <span className="plan-overdue">Overdue</span> : null}
          <span>{frequencyLabel(item.frequency)}</span>
          {showDueDate ? <span>Due {formatShortDate(item.due_date)}</span> : null}
          {item.is_price_creep ? <PriceCreepBadge priceChangeBps={item.price_change_bps} /> : null}
          {item.is_mandatory ? null : <span className="plan-tag">Optional</span>}
        </p>
      </div>
      <Money minor={item.amount_minor} className="plan-bill-amount" />
    </li>
  );
}
