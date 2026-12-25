import { ExportLink } from "@/components/figures";
import { SimpleList } from "@/components/simple-list";
import { Heading } from "@/components/ui";
import { dateTime, words } from "@/lib/api";

export default function Audit() {
  return <><Heading title="Audit trail" note="Every change made through TextileFlow. Entries cannot be edited or deleted."><ExportLink kind="audit">Download the latest 5,000 entries (CSV)</ExportLink></Heading>
    <SimpleList path="/audit" columns={[{ label: "Time", cell: (a) => <span className="whitespace-nowrap">{dateTime(a.at)}</span> }, { label: "Person", cell: (a) => a.who ?? "System" }, { label: "Action", cell: (a) => words(a.action.replace(".", " ")) }, { label: "Record", cell: (a) => `${words(a.entity_type)} ${a.entity_id}` },
      { label: "Details", cell: (a) => <code className="text-xs break-all text-muted">{JSON.stringify(a.detail)}</code> }]} /></>;
}
