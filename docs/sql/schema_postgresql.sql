-- Generated from datapulse/storage/models.py (postgresql). Tables are created automatically on first run.

CREATE TABLE datasets (
	id SERIAL NOT NULL, 
	workspace_id VARCHAR(64) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	filename VARCHAR(255) NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	n_rows INTEGER NOT NULL, 
	n_cols INTEGER NOT NULL, 
	size_bytes INTEGER NOT NULL, 
	uploaded_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_dataset_ws_name ON datasets (workspace_id, name);

CREATE INDEX ix_datasets_workspace_id ON datasets (workspace_id);

CREATE TABLE assessments (
	id SERIAL NOT NULL, 
	dataset_id INTEGER NOT NULL, 
	workspace_id VARCHAR(64) NOT NULL, 
	dataset_name VARCHAR(200) NOT NULL, 
	label VARCHAR(50) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	as_of VARCHAR(10) NOT NULL, 
	overall_score FLOAT, 
	band VARCHAR(20) NOT NULL, 
	raw_band VARCHAR(20) NOT NULL, 
	gated BOOLEAN NOT NULL, 
	clean_record_rate FLOAT NOT NULL, 
	n_rows INTEGER NOT NULL, 
	n_issues INTEGER NOT NULL, 
	n_critical INTEGER NOT NULL, 
	n_high INTEGER NOT NULL, 
	dimension_scores JSON NOT NULL, 
	weights JSON NOT NULL, 
	rules_yaml TEXT NOT NULL, 
	notes JSON NOT NULL, 
	duration_s FLOAT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(dataset_id) REFERENCES datasets (id) ON DELETE CASCADE
);

CREATE INDEX ix_assessments_created_at ON assessments (created_at);

CREATE INDEX ix_assessments_dataset_id ON assessments (dataset_id);

CREATE INDEX ix_assess_ws_ds_time ON assessments (workspace_id, dataset_name, created_at);

CREATE INDEX ix_assessments_workspace_id ON assessments (workspace_id);

CREATE TABLE cleaning_runs (
	id SERIAL NOT NULL, 
	workspace_id VARCHAR(64) NOT NULL, 
	source_assessment_id INTEGER NOT NULL, 
	result_assessment_id INTEGER, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	operations JSON NOT NULL, 
	rows_before INTEGER NOT NULL, 
	rows_after INTEGER NOT NULL, 
	cells_changed INTEGER NOT NULL, 
	score_before FLOAT, 
	score_after FLOAT, 
	PRIMARY KEY (id), 
	FOREIGN KEY(source_assessment_id) REFERENCES assessments (id) ON DELETE CASCADE, 
	FOREIGN KEY(result_assessment_id) REFERENCES assessments (id)
);

CREATE INDEX ix_cleaning_runs_workspace_id ON cleaning_runs (workspace_id);

CREATE TABLE column_profiles (
	id SERIAL NOT NULL, 
	assessment_id INTEGER NOT NULL, 
	column_name VARCHAR(200) NOT NULL, 
	semantic_type VARCHAR(30) NOT NULL, 
	missing_pct FLOAT NOT NULL, 
	n_unique INTEGER NOT NULL, 
	stats JSON NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(assessment_id) REFERENCES assessments (id) ON DELETE CASCADE
);

CREATE INDEX ix_column_profiles_assessment_id ON column_profiles (assessment_id);

CREATE TABLE issues (
	id SERIAL NOT NULL, 
	assessment_id INTEGER NOT NULL, 
	issue_key VARCHAR(16) NOT NULL, 
	"check" VARCHAR(50) NOT NULL, 
	title VARCHAR(300) NOT NULL, 
	dimension VARCHAR(30) NOT NULL, 
	column_name VARCHAR(200), 
	severity VARCHAR(10) NOT NULL, 
	affected_count INTEGER NOT NULL, 
	evaluated_count INTEGER NOT NULL, 
	affected_pct FLOAT NOT NULL, 
	detection VARCHAR(20) NOT NULL, 
	scored BOOLEAN NOT NULL, 
	needs_business_context BOOLEAN NOT NULL, 
	description TEXT NOT NULL, 
	recommendation TEXT NOT NULL, 
	evidence JSON NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(assessment_id) REFERENCES assessments (id) ON DELETE CASCADE
);

CREATE INDEX ix_issues_severity ON issues (severity);

CREATE INDEX ix_issues_assessment_id ON issues (assessment_id);

CREATE INDEX ix_issues_dimension ON issues (dimension);

CREATE INDEX ix_issues_check ON issues ("check");
