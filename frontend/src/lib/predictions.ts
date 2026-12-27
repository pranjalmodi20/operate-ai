import { endpoint, read } from "@/lib/workspaces";

export type DelayPrediction = {
  task_id: string;
  title: string;
  source: "model" | "rules" | "unavailable";
  model_version: string | null;
  prediction_timestamp: string;
  deadline_at: string | null;
  delay_probability: number | null;
  rule_flag: boolean | null;
  rule_reasons: string[];
  explanations: {
    feature: string;
    label: string;
    value: number;
    reference_value: number;
    probability_difference: number;
  }[];
};

type Predictions = {
  source: "model" | "rules";
  model_version: string | null;
  prediction_timestamp: string;
  horizon_days: number;
  items: DelayPrediction[];
  has_more: boolean;
};

export function projectPredictions(workspace: string, project: string, page: number) {
  return read<Predictions>(
    `${endpoint(workspace)}/projects/${encodeURIComponent(project)}/intelligence/predictions?page=${page}`,
  );
}
