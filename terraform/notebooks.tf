# Notebook の中身は fabric/ 配下の定義ファイルを正とし、Terraform から参照する。
# 形式は microsoft/fabric プロバイダ 1.x のスキーマ（format はトップレベル属性、
# definition はパート名 -> { source = ファイルパス } のマップ）。
resource "fabric_notebook" "nb_01_silver" {
  workspace_id = local.workspace_id
  display_name = "nb_01_silver"
  format       = "ipynb"

  definition = {
    "notebook-content.ipynb" = {
      source = "${path.module}/../fabric/nb_01_silver.Notebook/notebook-content.ipynb"
    }
  }
}

resource "fabric_notebook" "nb_02_detect" {
  workspace_id = local.workspace_id
  display_name = "nb_02_detect"
  format       = "ipynb"

  definition = {
    "notebook-content.ipynb" = {
      source = "${path.module}/../fabric/nb_02_detect.Notebook/notebook-content.ipynb"
    }
  }
}
