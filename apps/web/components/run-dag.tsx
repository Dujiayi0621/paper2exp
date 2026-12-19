"use client";

import * as React from "react";
import {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import {
  BadgeCheck,
  Code2,
  Container,
  FileBarChart2,
  FileText,
  GitFork,
  Grid3X3,
  LineChart,
  ListChecks,
  PlayCircle,
  ScanText,
  ShieldCheck,
  Sparkles,
  type LucideIcon,
} from "lucide-react";
import { Loader2 } from "lucide-react";

import { STAGES, STAGE_KEYS, STATUS_DOT_CLASS, STATUS_LABEL } from "@/lib/constants";
import type { Stage, StageInfo } from "@/lib/types";

import { cn } from "./ui";

const STAGE_ICON: Record<string, LucideIcon> = {
  S0: FileText,
  S1: ScanText,
  S2: Sparkles,
  G1: ShieldCheck,
  S3: GitFork,
  S4: Container,
  S5: LineChart,
  S6: Code2,
  G2: BadgeCheck,
  S7: Grid3X3,
  S8: PlayCircle,
  S9: FileBarChart2,
};

const X_STEP = 212;
const Y_STEP = 136;
const X0 = 34;
const Y0 = 28;

const POSITION_COL: Record<string, { col: number; row: number }> = {
  S0: { col: 0, row: 0 },
  S1: { col: 1, row: 0 },
  S2: { col: 2, row: 0 },
  G1: { col: 3, row: 0 },
  S3: { col: 3, row: 1 },
  S4: { col: 2, row: 1 },
  S5: { col: 1, row: 1 },
  S6: { col: 0, row: 1 },
  G2: { col: 0, row: 2 },
  S7: { col: 1, row: 2 },
  S8: { col: 2, row: 2 },
  S9: { col: 3, row: 2 },
};

function posOf(key: string) {
  const pos = POSITION_COL[key] || { col: 0, row: 0 };
  return { x: pos.col * X_STEP + X0, y: pos.row * Y_STEP + Y0 };
}

function sideOf(aKey: string, bKey: string): "left" | "right" | "top" | "bottom" {
  const a = posOf(aKey);
  const b = posOf(bKey);
  if (Math.abs(b.x - a.x) >= Math.abs(b.y - a.y)) return b.x >= a.x ? "right" : "left";
  return b.y >= a.y ? "bottom" : "top";
}

const OPPOSITE: Record<string, "left" | "right" | "top" | "bottom"> = {
  left: "right",
  right: "left",
  top: "bottom",
  bottom: "top",
};

const POSITION_VALUE: Record<string, Position> = {
  left: Position.Left,
  right: Position.Right,
  top: Position.Top,
  bottom: Position.Bottom,
};

interface StageNodeData extends Record<string, unknown> {
  stage: Stage;
  meta: StageInfo;
  selected: boolean;
  onSelect: (key: string) => void;
}

type StageFlowNode = Node<StageNodeData, "stageNode">;

function edgeColor(status?: string): string {
  if (status === "succeeded") return "#0f766e";
  if (status === "failed" || status === "exhausted") return "#e11d48";
  if (status === "running") return "#0284c7";
  if (status === "waiting_human") return "#d97706";
  return "#cbd5e1";
}

function StageNode({ data }: NodeProps<StageFlowNode>) {
  const { stage, meta, selected, onSelect } = data;
  const isGate = meta.kind === "gate";
  const Icon = STAGE_ICON[stage.key] || FileText;
  const status = stage.status;
  const waiting = status === "waiting_human";
  const running = status === "running";
  const failed = status === "failed" || status === "exhausted";
  const pending = status === "pending";
  const skipped = status === "skipped";
  const done = status === "succeeded";

  const handleCommon = "!h-2 !w-2 !border-0 !bg-transparent !opacity-0";

  if (isGate) {
    return (
      <div
        className="relative flex h-[104px] w-[168px] cursor-pointer select-none flex-col items-center justify-center"
        onClick={() => onSelect(stage.key)}
      >
        <Handle id="source-left" type="source" position={Position.Left} className={handleCommon} />
        <Handle id="source-right" type="source" position={Position.Right} className={handleCommon} />
        <Handle id="source-top" type="source" position={Position.Top} className={handleCommon} />
        <Handle id="source-bottom" type="source" position={Position.Bottom} className={handleCommon} />
        <Handle id="target-left" type="target" position={Position.Left} className={handleCommon} />
        <Handle id="target-right" type="target" position={Position.Right} className={handleCommon} />
        <Handle id="target-top" type="target" position={Position.Top} className={handleCommon} />
        <Handle id="target-bottom" type="target" position={Position.Bottom} className={handleCommon} />

        <div className="relative flex h-[62px] w-[62px] items-center justify-center">
          <div
            className={cn(
              "absolute inset-0 rotate-45 rounded-[16px] border-2 bg-white transition",
              waiting
                ? "animate-gate-pulse border-amber-400 bg-amber-50"
                : done
                  ? "border-teal-600 bg-teal-50"
                  : failed
                    ? "border-rose-400 bg-rose-50"
                    : skipped
                      ? "border-slate-200 bg-slate-50"
                      : "border-slate-300 bg-white",
              selected && "ring-4 ring-teal-500/15",
            )}
          />
          <div
            className={cn(
              "relative z-10 flex h-8 w-8 items-center justify-center rounded-lg bg-white shadow-sm",
              waiting ? "text-amber-600" : done ? "text-teal-700" : failed ? "text-rose-600" : "text-slate-400",
            )}
          >
            {running ? <Loader2 className="h-4 w-4 animate-spin" /> : done ? <BadgeCheck className="h-4 w-4" /> : <Icon className="h-4 w-4" />}
          </div>
        </div>
        <div className="relative z-10 -mt-1 rounded-full border border-slate-200 bg-white px-2.5 py-0.5 text-[10px] font-semibold text-slate-700 shadow-sm">
          {stage.key} · {meta.name}
        </div>
        <span
          className={cn(
            "mt-1 text-[10px] font-medium",
            waiting ? "text-amber-700" : done ? "text-teal-700" : failed ? "text-rose-600" : skipped ? "text-slate-400" : "text-slate-500",
          )}
        >
          {waiting ? "等待人工审批" : STATUS_LABEL[status] || status}
        </span>
      </div>
    );
  }

  return (
    <div
      className={cn(
        "relative flex h-[86px] w-[168px] cursor-pointer select-none flex-col justify-between rounded-2xl border bg-white px-3.5 py-3 transition",
        selected
          ? "border-teal-600 shadow-[0_0_0_4px_rgba(15,118,110,0.10)]"
          : pending
            ? "border-slate-200/80 hover:border-slate-300"
            : running
              ? "border-sky-300 shadow-[0_0_0_4px_rgba(2,132,199,0.08)]"
              : done
                ? "border-teal-200 hover:border-teal-300"
                : failed
                  ? "border-rose-300 bg-rose-50/30"
                  : "border-slate-200 opacity-70",
      )}
      onClick={() => onSelect(stage.key)}
    >
      <Handle id="source-left" type="source" position={Position.Left} className={handleCommon} />
      <Handle id="source-right" type="source" position={Position.Right} className={handleCommon} />
      <Handle id="source-top" type="source" position={Position.Top} className={handleCommon} />
      <Handle id="source-bottom" type="source" position={Position.Bottom} className={handleCommon} />
      <Handle id="target-left" type="target" position={Position.Left} className={handleCommon} />
      <Handle id="target-right" type="target" position={Position.Right} className={handleCommon} />
      <Handle id="target-top" type="target" position={Position.Top} className={handleCommon} />
      <Handle id="target-bottom" type="target" position={Position.Bottom} className={handleCommon} />

      <div className="flex items-center justify-between gap-2">
        <span
          className={cn(
            "flex h-7 w-7 items-center justify-center rounded-lg",
            running
              ? "bg-sky-50 text-sky-600"
              : done
                ? "bg-teal-50 text-teal-700"
                : failed
                  ? "bg-rose-50 text-rose-600"
                  : "bg-slate-100 text-slate-400",
          )}
        >
          {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Icon className="h-3.5 w-3.5" />}
        </span>
        <span className="font-mono text-[10px] font-semibold tracking-wide text-slate-400">{stage.key}</span>
      </div>
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <p className={cn("truncate text-xs font-semibold", pending || skipped ? "text-slate-500" : "text-slate-900")}>
            {meta.name}
          </p>
          <div className="mt-0.5 flex items-center gap-1.5">
            <span className={cn("h-1.5 w-1.5 rounded-full", STATUS_DOT_CLASS[status] || "bg-slate-300")} />
            <span
              className={cn(
                "text-[10px] font-medium",
                running ? "text-sky-700" : done ? "text-teal-700" : failed ? "text-rose-600" : "text-slate-400",
              )}
            >
              {STATUS_LABEL[status] || status}
              {stage.attempts_count > 1 ? ` · 第 ${stage.attempts_count} 次` : ""}
            </span>
          </div>
        </div>
        {selected ? <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-teal-600" /> : null}
      </div>
    </div>
  );
}

const nodeTypes = { stageNode: StageNode };

export function RunDag({
  stages,
  selectedKey,
  onSelect,
  height = 420,
}: {
  stages: Stage[];
  selectedKey: string | null;
  onSelect: (key: string) => void;
  height?: number;
}) {
  const stageByKey = React.useMemo(() => {
    const map = new Map<string, Stage>();
    for (const stage of stages) map.set(stage.key, stage);
    return map;
  }, [stages]);
  const metaByKey = React.useMemo(() => {
    const map = new Map<string, StageInfo>();
    for (const stage of STAGES) map.set(stage.key, stage);
    return map;
  }, []);

  const nodes = React.useMemo<StageFlowNode[]>(() => {
    return STAGE_KEYS.flatMap((key) => {
      const meta = metaByKey.get(key);
      if (!meta) return [];
      const stage =
        stageByKey.get(key) ||
        ({
          id: key,
          key,
          name: meta.name,
          status: "pending",
          attempt: 1,
          attempts_count: 1,
          started_at: null,
          ended_at: null,
          error: "",
          error_category: "",
          progress: 0,
          output: {},
        } satisfies Stage);
      const node: StageFlowNode = {
        id: key,
        type: "stageNode",
        position: posOf(key),
        data: { stage, meta, selected: selectedKey === key, onSelect },
        draggable: false,
        selectable: false,
        connectable: false,
      };
      return [node];
    });
  }, [metaByKey, onSelect, selectedKey, stageByKey]);

  const edges = React.useMemo<Edge[]>(() => {
    const result: Edge[] = [];
    for (let index = 0; index < STAGE_KEYS.length - 1; index += 1) {
      const source = STAGE_KEYS[index];
      const target = STAGE_KEYS[index + 1];
      const side = sideOf(source, target);
      const targetSide = OPPOSITE[side];
      const targetStage = stageByKey.get(target);
      const color = edgeColor(targetStage?.status);
      result.push({
        id: `${source}-${target}`,
        source,
        target,
        sourceHandle: `source-${side}`,
        targetHandle: `target-${targetSide}`,
        type: "smoothstep",
        animated: targetStage?.status === "running",
        style: { stroke: color, strokeWidth: targetStage?.status === "pending" ? 1.3 : 1.8, strokeDasharray: targetStage?.status === "skipped" ? "4 4" : undefined },
        markerEnd: { type: MarkerType.ArrowClosed, width: 15, height: 15, color },
      });
    }
    return result;
  }, [stageByKey]);

  return (
    <div className="h-full w-full" style={{ height }}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.16, maxZoom: 1.05 }}
        minZoom={0.45}
        maxZoom={1.2}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        panOnScroll={false}
        zoomOnScroll={false}
        zoomOnPinch
        zoomOnDoubleClick={false}
        onNodeClick={(_event, node) => onSelect(node.id)}
        proOptions={{ hideAttribution: true }}
        className="bg-transparent"
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="#d7e2df" />
        <Controls
          showInteractive={false}
          className="!bottom-2 !left-2 !rounded-lg !border !border-slate-200 !bg-white !shadow-sm [&_button]:!border-slate-100 [&_button]:!bg-white [&_button]:!text-slate-500 [&_button:hover]:!bg-slate-50"
        />
      </ReactFlow>
    </div>
  );
}
