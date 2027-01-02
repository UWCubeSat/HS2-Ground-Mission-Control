## HS2 dashboards

Grafana dashboards for HuskySat-2, synced from `docker/grafana/dashboards/` in the repository.

### Info

The Info tab shows subsystem health, fault flags and fatal events, along with state history and EPS and ADCS telemetry.

- **Subsystem health:** satellite mode, charger, ADCS, battery, command errors, late pings, dropped events
- **Faults:** charger fault registers, FATAL assertions, live event log
- **History:** satellite, charger and ADCS states over time
- **EPS:** battery voltage, state of charge, rail currents, last fault values
- **ADCS:** pointing error, attitude uncertainty, star-tracker fix age, eclipse, controller status
- **Thermal:** no channels in the flight software yet

### Commanding

Send commands from the dashboard's **Commanding** tab:
 
1. Pick the **System**, **Subsystem**, **Component** and **Command**.
2. Add a comment if you want, then click **Send**.
3. Check the **Logs** panel. **Q**, **R** and **S** mean the command was queued, released and sent.
 
A "Yamcs accepted" message means Yamcs took the command, not that the flight computer ran it.


### Important files

Paths are from the repository root.

| File | What it is |
|---|---|
| `docker/grafana/dashboards/hs2-dashboard.json` | The health and faults dashboard |
| `docker/grafana/maps/ground_stations.geojson` | Ground stations on the Ground track map. The Satellite 3D panel keeps its own copy under Locations, so change both |
| `docker/grafana/custom.css` | UW styling |
| `docker/grafana/grafana.ini` | Grafana settings, including the home dashboard |
| `docker/grafana/provisioning/datasources/yamcs.yaml` | Connection from Grafana to Yamcs |
| `src/main/yamcs/commands/commands.xml` | Command definitions, generated from F Prime (don't edit by hand) |
| `src/main/yamcs/etc/yamcs.myproject.yaml` | Yamcs links and databases |

### Editing
 
Click **Save** in Grafana to write changes to the JSON file, then commit and push. 

File changes, such as from `git pull`, appear in Grafana within about a minute.
