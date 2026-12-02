export type Json = null | boolean | number | string | Json[] | {
    [key: string]: Json;
};
export type Config = Record<string, Json>;
export interface NodeDef {
    id: string;
    kind: string;
    depends_on: string[];
    config: Config;
    input_schema?: {
        type: string;
    } | null;
    output_schema?: {
        type: string;
    } | null;
    when?: {
        node: string;
    } | null;
    [key: string]: unknown;
}
export interface Pipeline {
    id: string;
    nodes: NodeDef[];
    [key: string]: unknown;
}
export type Point = [
    number,
    number
];
export type Draft = {
    pipeline: Pipeline;
    positions: Record<string, Point>;
};
export interface Run {
    id: string;
    pipeline: string;
    status: string;
    nodes?: {
        id: string;
        status: string;
        artifact: string | null;
    }[];
    snapshot?: Pipeline;
}
export interface Status {
    active: string | null;
    busy: boolean;
    error: string | null;
    worker: boolean;
    worker_error: string | null;
}
export interface Health {
    ready: boolean;
    security_runtime?: {
        meets_reviewed_floors: boolean;
    };
    platform: string;
    architecture: string;
    python: string;
    checks: {
        name: string;
        status: string;
        detail: string;
    }[];
    created?: string[];
}
export interface LocalService {
    service: string;
    status: string;
    models: string[];
}
export interface Catalog {
    kinds: string[];
    objectives: string[];
    models: string[];
    embedding_models?: string[];
}
