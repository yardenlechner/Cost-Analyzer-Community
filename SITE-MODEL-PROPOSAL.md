# Review a site model from SMF files

In Studio, choose **Load data → Start with raw SMF files** to open **Analyze files**.

1. **Choose files.** Click **Choose SMF files** and leave **Site model (JSON)** empty. Under **Framing and site inputs**, check the framing. If your site uses different CPC or LPAR names, supply the authoritative `sid,cpc,lpar` CSV.
2. **Check readiness.** Choose **Analyze in browser**. In **Overview → Capture readiness**, compare headers with decoded intervals, registrations and workload rows. Open a row for instructions. If a subtype is missing, check your filter and framing and add the corresponding records for the same period. Choose **Change inputs** and analyze again.
3. **Review the model.** Under **Confirm your site and products**, compare the proposed roster, native identities and RMF writers with your site records. Verify the local start, exclusive end and interval. Check the [coverage and product rules](#coverage-and-product-rules) below. If every RMF interval supports the same offset and the UTC bounds are whole hours, you can also include those UTC bounds.
4. **Run analysis.** Confirm the roster, local bounds and interval. Choose **Apply model and run**. Workbench uses the same captures, framing and SID map without a download. Check the modeled peaks in **Overview**. With the same inputs still selected, use **Edit model from capture** to revise your choices and confirm again.

## Coverage and product rules

**Capacity.** The model uses a fixed roster and the observed window. Check each writer’s unique interval starts against the expected count when a common grid is available. A duplicate start cannot fill a missing interval. Supply continuous RMF 70-1 intervals for the same whole local hours on every partition. Resolve conflicting observations, two SIDs on the same partition or aliases that combine or split observed CPCs before running or exporting the model.

**Products.** Leave all products unchecked for capacity only. Otherwise, check **Include** for individual products or use **Select all eligible products**. Give each a distinct **Local model name**. Rules use the exact owner and product ID. Eligibility requires a registration with flag `00` in the observed window and mapped recording systems. Check the evidence shown for unavailable products.

**Recording coverage.** Open **SMF 89 recording systems** to compare fully covered hours with modeled hours for each writer. Correct mismatched mappings or supply matching 89-1 records for missing hours. An explicit empty recording interval contributes to coverage. Attest to completeness only if the extract includes all relevant entries within the hours it covers. An absent registration can then indicate inactivity in a fully covered hour. Missing hours remain unresolved. Registered entries with an unidentified owner or product ID in the window prevent attestation.

## Save and replay a model

To add optional inputs before running, confirm the model and choose **Use model in Analyze files**. Workbench selects the generated JSON locally. Choose your settings and click **Analyze in browser**. Changing captures, framing or the SID map clears this generated model. If your browser cannot fill the model field, use manual replay.

After confirmation, choose **Download site model JSON** to save `site-model.json`. For manual replay, choose **Open Analyze files to replay**, keep the same captures and framing, select the saved JSON under **Site model (JSON)** and supply the same SID map if used. Choose **Analyze in browser**. The saved model contains the confirmed capacity scope and chosen registration rules. Licensing, pricing, NO89 declarations and full-month collection are separate site inputs.

## Reproduce the results

Run the browser-only app from a hosted or local build. The table lists the checked-in inputs.

| Capture files | SID map | Approved product rules | Original Workbench peak |
|---|---|---|---|
| `examples/synthetic70.rdw` and `examples/evidence89.rdw` | `examples/synthetic70-map.csv` | `DEMO / DM000001` with completeness attested | CPC-A 155 MSU and registered product 155 MSU |

[Browser Workbench build and operation](webapp/README.md) · [BMC Model Builder tasks](https://docs.bmc.com/xwiki/bin/view/Mainframe/Ops/BMC-AMI-Cost-Management/bacostm264/Customizing-after-installation/Setting-up-BMC-AMI-Cost-Management/Defining-Model-Builder-Tasks/)
