export type Side='right'|'left';
export type Plane='coronal'|'axial'|'sagittal';
export type ReviewStatus='unreviewed'|'confirmed'|'excluded';
export interface Metrics {dimensions_mm:number[];voxel_count:number;volume_mm3:number;mass_g:number;density_g_cm3:number;hu_min:number;hu_max:number;hu_mean:number}
export interface Finding {layer:number;class_id:number;x:number;y:number;width:number;height:number;confidence:number}
export interface Stone {id:string;side:Side;layer:number;center_xyz:number[];center_lps_mm:number[];lower_xyz:number[];upper_xyz:number[];confidence:number;metrics:Metrics;warnings:string[]}
export interface Kidney {side:Side;lower_xyz:number[];upper_xyz:number[];detected_layers:number;representation:string}
export interface Result {study_id:string;patient_id:string;study_date:string;series:string;shape_zyx:number[];spacing_xyz_mm:number[];index_xyz_to_lps:number[][];stones:Stone[];kidneys:Kidney[];findings:Finding[];warnings:string[];algorithm_version:string;model_sha256:string;timings_seconds:Record<string,number>}
export interface Study {deletion_pending?:number;analysis_root?:string|null;parent_id?:string|null;analysis_version?:number;requested_by?:string|null;owner?:string|null;removed_at?:string|null;archived_at?:string|null;id:string;name:string;state:'uploading'|'queued'|'running'|'complete'|'failed'|'cancelling'|'cancelled'|'awaiting_series'|'archiving'|'archived';created:string;error:string|null;revision:number;progress?:{percent:number;stage:string};result?:Result;decisions?:Record<string,ReviewStatus>;events?:unknown[];window?:{center:number;width:number}}
export interface Mesh {vertices:number[][];triangles:number[][];coordinate_frame:string}
