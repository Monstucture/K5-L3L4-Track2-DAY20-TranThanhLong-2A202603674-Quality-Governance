# Báo cáo công bố orders

Trả lời năm câu R7 bằng kết quả của chính lần chạy đã nộp. Mỗi câu 3–6 câu văn, toàn báo cáo tối đa 2 trang. Nêu số đo hoặc ID, đường dẫn và cơ chế tạo kết quả.

Giữ các tiêu đề và viết câu trả lời ngay dưới dòng nguồn số liệu.

## R1 · Chất lượng và đối soát

Trên dữ liệu tích hợp, kết quả gồm Q01 `32/4054` (`HOLD`), Q02 `8/2000` (`HOLD`), Q03 `9/4252` (`QUARANTINE`), Q04 `27/4252` (`QUARANTINE`), Q05 `162/4090` (`WARN`) và Q06 `60/4252` (`PASS` với ngưỡng `95%`, kèm `WARN`). Q05 và Q06 dùng `WARN` nên không chặn lô; nếu đổi sang `HOLD`, lô sẽ bị giữ thay vì `PUBLISH` (`1630` hàng Gold, `358,429,000` VND, `42` nhóm). Gold phải đối soát theo nhóm để tránh sai lệch giữa các nhóm bù trừ nhau—như `O-1042` có `240000` VND ở Silver nhưng Gold tính trùng thành `480000` VND, gây `HOLD` (`GROUP_MISMATCH`) và giữ con trỏ tại `gold-prev`.

## R2 · Nguồn đối chứng

>{"batch_id":"integration","code":"ACCURACY_MISMATCH","ingest_id":"orders:0:816","raw_ref":"order_events.jsonl#L817","rule_id":"Q01","run_id":"ecdb7c50-584e-5ea2-90b8-f0f0f1323726"}

\data\integration\order_events.jsonl
>{"after":{"amount_vnd":261500,"currency":"VND","customer_id":"C-0141","delivery_note":"","event_at":"2026-12-01T10:23:00Z","order_id":"O-00141","status":"paid"},"ingest_id":"orders:0:816","ingest_ts":"2026-12-01T10:24:09Z","op":"u","source":{"db":"office","offset":816,"partition":0,"source_seq":2,"table":"orders"}}

On payment:
>data\integration\payments_ledger.csv:290:O-00141,1,241000
>data\integration\payments_ledger.csv:291:O-00141,2,261000

Đơn trên có `amount_vnd` và `status` hợp lệ nên qua Q04, nhưng vẫn bị Q01 bắt vì `<lệch amount_vnd hoặc thiếu dòng>` khi đối chiếu với `payments_ledger.csv`. Kiểm tra validity (Q04) chỉ bảo đảm đúng định dạng chứ không bảo đảm đúng giao dịch thực tế. Hệ thật cần nguồn đối chứng độc lập là sổ cái thanh toán (`payments_ledger`) và snapshot trạng thái tại cutoff.

## R3 · Hợp đồng và RACI

Cổng CI chặn `minor_rename` (`BREAKING_REQUIRES_MAJOR` vì phá tương thích mà không tăng major), chặn `major_unapproved` (`MISSING_CONSUMER_APPROVAL` vì thiếu phê duyệt khớp `candidate_sha256`), và cho qua `major_approved` (`MIGRATION_VERIFIED`, `fixture_check: PASS`). Để đổi `status` sang `order_status`, cần nâng lên `2.0.0`, giữ song song cả hai cột trong giai đoạn chuyển tiếp (1–2 tuần) và lấy đủ phê duyệt từ các consumer bắt buộc trong `contracts/ownership.yaml`. 

Dòng RACI:

```code
change_raci:
  orders_owner: A
  orders_steward: R
  platform_custodian: R
  privacy_officer: C
consumers:
  - {id: revenue_dashboard, approval_required: true, raci: C}
  - {id: cancel_training_set, approval_required: true, raci: C}
  - {id: orders_agent, approval_required: true, raci: C}
```
## R4 · Lineage và độ phủ

```code
{"eventTime":"2026-12-03T02:00:00Z","eventType":"START","inputs":[{"facets":{"version":{"_producer":"https://github.com/VinUni-AI20k/GD2-Track2-Day20-Quality-Governance-Lab/releases/tag/v1.0.0","_schemaURL":"https://openlineage.io/spec/facets/1-0-0/DatasetVersionDatasetFacet.json","datasetVersion":"delta:14"}},"name":"bronze.order_events","namespace":"urn:ai20k:t2:day20"}],"job":{"facets":{},"name":"normalize_orders","namespace":"urn:ai20k:t2:day20"},"outputs":[],"producer":"https://github.com/VinUni-AI20k/GD2-Track2-Day20-Quality-Governance-Lab/releases/tag/v1.0.0","run":{"facets":{},"runId":"7924f02e-8cad-5692-bb04-7b3993fccb16"},"schemaURL":"https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"}
```

Job `normalize_orders` chạy với mã `7924f02e-8cad-5692-bb04-7b3993fccb16`, tạo đường dẫn tới `serving.orders_agent/order_status` là `source.orders/status → bronze.order_events/after.status → silver.orders/status → serving.orders_agent/order_status`. Độ phủ `2/3` mới xác nhận chắc chắn nhánh từ Bronze (`CONFIRMED_IMPACT`), còn nhánh từ nguồn (`from_source`) chỉ ở mức dự đoán (`POSSIBLE_IMPACT`). Cần bổ sung cặp sự kiện `START` rồi `COMPLETE` (cùng `job` và `runId`) kèm `columnLineage` cho bước còn thiếu (`source.orders/status → bronze.order_events/after.status`) để đạt `3/3`.

## R5 · Quyền đọc và lưu giữ

>{"action":"read","decision":"DENY","event_time":"2026-12-03T02:00:00Z","principal_id":"agent_north","reason":"REGION_DENIED","region":"SOUTH","request_id":"req-03","resource":"orders_agent","row_count":0}


Yêu cầu `req-01` (`NORTH`) được `ALLOW_REGION` với `1` lượt SQL trả về 1 dòng đã che (`n***@orders.invalid`, `[PHONE]`, `[EMAIL]`), còn `req-03` bị từ chối (`REGION_DENIED`) với `0` lượt SQL và trả `[]`; bộ quét PII đạt `tp=78, fp=0, fn=0`. Khi detector bỏ sót (như `full_name`, `customer_id`), nhãn hợp đồng (`restricted`/`internal`), projection của view và kiểm soát vùng vẫn chặn lộ dữ liệu. Theo Luật 91/2025/QH15 (Điều 2 khoản 1, 11; Điều 3 khoản 2–4; Điều 14 khoản 1, 3) và Nghị định 356/2025/NĐ-CP (Điều 3 khoản 1, 7, 11; Điều 9 khoản 2 điểm b–c), các trường `full_name`, `email`, `phone`, `national_id` và khóa liên kết `customer_id` cần được bảo vệ—view `serving.orders_agent` đã thu hẹp cột, che email/ghi chú và lọc theo vùng (dù `masked_email`/`order_id` vẫn cần kiểm soát liên kết chéo), còn `quarantine` đề xuất giữ tối đa 30 ngày để đối soát/phát lại rồi xóa hoặc hủy an toàn sớm hơn khi xong mục đích.