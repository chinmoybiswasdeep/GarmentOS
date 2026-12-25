# Build, buy or open source

For each part of a factory system: what it is for, what it must connect to, what to check, and the options.
No vendor quotes or certifications are given here: none were requested. "Verify" lists what to ask or
measure before deciding. Where a specialist is needed, it says so.

| Part | Objective | Interfaces | Verify before choosing | Options | Notes |
|---|---|---|---|---|---|
| ERP (orders, stock, accounts) | One record of orders, stock and money | Accounting, banks, buyers' portals | Local support, Bangla/English UI, data export, licence per user, customisation cost, who owns the database | Buy (local or international ERP); open source (Odoo community, ERPNext); custom (GarmentOS TextileFlow) | A factory with a working ERP should keep it; GarmentOS would then read from and write to it through its API, not replace it |
| MES (line output, plans) | Know what each line made and what it will make | ERP orders, line terminals, machine counters | How output is counted today; tablets or counters per line; network on the floor | Buy (garment MES); custom (TextileFlow planning) | Line-level counting needs devices and discipline more than software |
| WMS (store locations) | Know where each roll and carton is | ERP stock, labels, scanners | Number of locations, labelling practice, scanner type | Buy; open source; custom (FactoryTrack batches) | Labels and the habit of scanning matter more than the software |
| Document extraction | Stop re-typing buyer orders and invoices | Email, ERP | Number of layouts, scanned share, languages, error tolerance | Rules (GarmentOS), a hosted document AI service, a local model | Hosted services receive the documents: a privacy decision for the owner. Rules failed on every unseen layout here; a local model got 93% of fields ([evaluation](../../evaluations/textileflow/extraction_unseen.md)) |
| Inspection camera and lighting | Consistent images of fabric | Edge computer, VisionQC | Fabric width and speed, resolution needed for the smallest defect, light uniformity, mounting, dust | Industrial line-scan or area cameras; USB cameras for a trial | **Specialist:** machine-vision integrator for optics and lighting. Results here are on generated images only |
| Edge computer | Run inspection next to the camera, keep working when the network drops | Camera, VisionQC, network | Heat, dust, power cuts, storage for buffering, remote updates | Industrial PC; small form-factor PC | The replay client already buffers and retries; size its disk for a day without network |
| QR / RFID | Identify rolls, bundles, cartons | Printers, scanners or readers, FactoryTrack | Label survival through washing and handling, read range, metal interference, cost per tag | QR on paper or synthetic labels; UHF RFID | **Specialist:** RFID site survey before any RFID purchase |
| PLC / industrial gateway | Read machine states and counts | Machines, MQTT | Machine makes and protocols (Modbus, OPC UA), who may touch control cabinets | Gateway vendors; open-source protocol bridges | **Specialist:** a qualified electrician or controls engineer. GarmentOS reads only; it never writes to a machine |
| MQTT broker | Carry device messages | Gateways, readers, FactoryTrack | Message rate, TLS, authentication per device, persistence | Open source (Mosquitto, EMQX community, amqtt used here); managed brokers | The demo broker runs without TLS on one machine |
| AGV fleet | Move material without people pushing trolleys | Fleet manager API, FactoryTrack transport tasks | Floor width, ramps, doors, Wi-Fi, safety standards, the fleet's own API | Vendor fleets only | **Specialist:** safety assessment by qualified people. GarmentOS sends no commands to any vehicle; its comparison is a simulation of a made-up floor, where the optimiser did not beat simple rules on average wait |
| Scheduling | Decide what each line makes next | Orders, materials, line capacity | Whether planners will accept a computed plan; how often plans change | Spreadsheet; MES module; custom (OR-Tools in TextileFlow) | Measure plan adherence before optimising the plan |
| Hosting | Run the system reliably | Office network, internet, backups | Power, internet uptime, who restarts things, backup location | On-premise PC or server; cloud; hybrid | On-premise keeps documents in the factory; cloud needs a data-processing agreement |

## How to compare options

For each candidate, write down in one table: the objective it serves, its interfaces, the constraints it must
meet on this site, licence and running costs (from the vendor, in writing), maintenance (who, how quickly),
data ownership and export, lock-in (what it costs to leave), and integration effort (in days, estimated by the
person who will do it). Then put the costs into the [ROI calculator](ROI.md) as inputs, not as conclusions.
