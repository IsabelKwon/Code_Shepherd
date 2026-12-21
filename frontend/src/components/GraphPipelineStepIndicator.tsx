import type { StepStatuses, StepName } from "@/types/graphPipeline";
import { GraphStatusDot } from "./GraphStatusDot";

const STEPS: { agent: StepName; desc: string }[] = [
  { agent: "Input",     desc: "Check link validity and ETag caching" },
  { agent: "Crawler",   desc: "Parse the DOM and clean text blocks" },
  { agent: "Extractor", desc: "Extract a structured schema with Gemini" },
  { agent: "Resolver",  desc: "Hybrid similarity matching and synonym merging" },
  { agent: "Writer",    desc: "Write to the Neo4j graph after HITL approval" },
];

interface GraphPipelineStepIndicatorProps {
  statuses: Partial<StepStatuses>;
}

export function GraphPipelineStepIndicator({ statuses }: GraphPipelineStepIndicatorProps) {
  return (
    <ol className="flex flex-col gap-2">
      {STEPS.map(({ agent, desc }) => {
        const status    = statuses[agent] ?? "PENDING";
        const isRunning = status === "RUNNING";
        return (
          <li
            key={agent}
            className={`flex items-start gap-2 rounded px-2 py-1.5 transition
              ${isRunning ? "bg-blue-50 font-bold text-blue-700" : "text-gray-600"}`}
          >
            <GraphStatusDot status={status} />
            <div>
              <p className="text-sm font-medium">{agent}</p>
              <p className="text-xs text-gray-400">{desc}</p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
