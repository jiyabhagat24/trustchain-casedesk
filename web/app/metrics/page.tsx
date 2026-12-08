import Link from "next/link";
import AppealSignal from "../AppealSignal";
import Proof from "../Proof";

export default function MetricsPage() {
  return (
    <main>
      <p><Link href="/">← Back to the case desk</Link></p>
      <h1>How we tested it</h1>
      <Proof />
      <AppealSignal about="" />
    </main>
  );
}
