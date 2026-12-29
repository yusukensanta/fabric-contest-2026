resource "fabric_data_pipeline" "pl_daily_detect" {
  workspace_id = local.workspace_id
  display_name = "pl_daily_detect"
  format       = "Default"

  definition = {
    "pipeline-content.json" = {
      source = "${path.module}/../fabric/pl_daily_detect.DataPipeline/pipeline-content.json"
    }
  }
}
