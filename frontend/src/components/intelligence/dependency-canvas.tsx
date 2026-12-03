"use client";

import {
  Background,
  Controls,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import { useMemo } from "react";

import { Card } from "@/components/ui/card";
import { type Report } from "@/lib/intelligence";
import { taskStatuses } from "@/lib/tasks";

export function DependencyCanvas({
  report,
  selected,
  onSelect,
}: {
  report: Report;
  selected: string;
  onSelect: (id: string) => void;
}) {
  const nodes = useMemo<Node[]>(() => {
    const nextRow = new Map<number, number>();
    return report.tasks.map((task) => {
      const row = nextRow.get(task.layer) ?? 0;
      nextRow.set(task.layer, row + 1);
      const blocked = task.blocked_by.length > 0;
      return {
        id: task.id,
        position: { x: task.layer * 270 + 20, y: row * 104 + 20 },
        sourcePosition: Position.Right,
        targetPosition: Position.Left,
        ariaLabel: task.title,
        selected: selected === task.id,
        style: {
          width: 205,
          padding: "9px 12px",
          textAlign: "left",
          borderRadius: 10,
          borderColor:
            selected === task.id || task.critical ? "#7950d8" : blocked ? "#d97706" : "#dad6e3",
          backgroundColor: task.critical ? "#f5f0ff" : blocked ? "#fff8eb" : "#fff",
          color: "#211b2c",
        },
        data: {
          label: (
            <div className="grid gap-1">
              <span className="line-clamp-2 text-xs font-semibold">{task.title}</span>
              <span className="text-[10px] text-muted-foreground">
                {taskStatuses[task.status]}
                {task.critical ? " · Critical" : ""}
                {blocked ? " · Blocked" : ""}
              </span>
            </div>
          ),
        },
      };
    });
  }, [report, selected]);
  const edges = useMemo<Edge[]>(() => {
    const path = new Set(
      report.critical_path.slice(1).map((id, i) => report.critical_path[i] + "/" + id),
    );
    return report.edges.map(({ source, target }) => {
      const id = source + "/" + target;
      const color = path.has(id) ? "#7950d8" : "#777183";
      return {
        id,
        source,
        target,
        type: "smoothstep",
        markerEnd: { type: MarkerType.ArrowClosed, color },
        style: { stroke: color, strokeWidth: path.has(id) ? 2.5 : 1.2 },
      };
    });
  }, [report]);

  return (
    <Card className="min-w-0 overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
        <h2 className="font-semibold">Dependency graph</h2>
        <p className="text-xs text-muted-foreground">
          Arrows point from prerequisite to dependent.
        </p>
      </div>
      {!nodes.length ? (
        <p className="p-6 text-sm text-muted-foreground">No tasks to graph.</p>
      ) : (
        <div
          className="h-[23rem] w-full bg-secondary/30 sm:h-[30rem]"
          role="region"
          aria-label="Interactive dependency graph"
        >
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodeClick={(_event, node) => onSelect(node.id)}
            nodesDraggable={false}
            nodesConnectable={false}
            elementsSelectable={false}
            edgesFocusable={false}
            fitView
            minZoom={0.12}
            maxZoom={2.5}
            fitViewOptions={{ padding: 0.18, maxZoom: 1.15 }}
            proOptions={{ hideAttribution: true }}
          >
            <Controls showInteractive={false} />
            <Background gap={20} />
          </ReactFlow>
        </div>
      )}
    </Card>
  );
}
