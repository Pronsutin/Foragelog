import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents
import org.kde.kirigami as Kirigami

PlasmoidItem {
    id: root

    // Finnish when the computer's language is Finnish; the server then sends its texts in Finnish too
    readonly property bool fi: Qt.locale().name.substring(0, 2) === "fi"
    readonly property var fiText: ({
        "Best bets": "Parhaat veikkaukset",
        "Refresh": "Päivitä",
        "Open Forage Log": "Avaa Sieniloki",
        "Place": "Paikka",
        "next 7 d": "seur. 7 vrk",
        "at": "–",
        "Best bets and conditions": "Parhaat veikkaukset ja olosuhteet",
        "Unexpected answer from the server": "Palvelimelta tuli odottamaton vastaus",
        "Forage Log server not reachable at %1": "Sienilokin palvelinta ei tavoitettu osoitteesta %1",
        "Nothing in season right now. Next up: %1 from about %2 (in %3 days).": "Nyt ei ole minkään lajin sesonki. Seuraavaksi: %1 noin %2 alkaen (%3 päivän päästä).",
        "Nothing in season according to your log.": "Kirjanpitosi mukaan minkään lajin sesonki ei ole nyt käynnissä.",
        "Updated %1": "Päivitetty %1"
    })
    function tr(s) { return (fi && fiText[s]) ? fiText[s] : s; }

    property var info: null
    property string problem: ""
    readonly property string server: (Plasmoid.configuration.serverUrl || "http://localhost:8765").replace(/\/+$/, "")

    Plasmoid.backgroundHints: PlasmaCore.Types.DefaultBackground | PlasmaCore.Types.ConfigurableBackground
    switchWidth: Kirigami.Units.gridUnit * 12
    switchHeight: Kirigami.Units.gridUnit * 10
    toolTipMainText: "Forage Log"
    toolTipSubText: info && info.bets.length > 0 ? info.bets[0].species + " at " + info.bets[0].place : root.tr("Best bets and conditions")

    function load() {
        var xhr = new XMLHttpRequest();
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return;
            if (xhr.status === 200) {
                try { root.info = JSON.parse(xhr.responseText); root.problem = ""; }
                catch (e) { root.problem = root.tr("Unexpected answer from the server"); }
            } else {
                root.problem = root.tr("Forage Log server not reachable at %1").arg(root.server);
            }
        };
        xhr.open("GET", root.query);
        xhr.send();
    }
    function num(v, unit) { return (v === null || v === undefined) ? "–" : (fi ? String(v).replace(".", ",") : v) + unit; }
    function mark(ok) { return ok === true ? "✓" : (ok === "near" ? "~" : (ok === false ? "✗" : "")); }

    Timer {
        interval: 10 * 60 * 1000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.load()
    }
    // reload whenever a setting changes
    readonly property string query: server + "/api/widget?bets=" + Plasmoid.configuration.bets + "&places=" + Plasmoid.configuration.places + "&lang=" + (fi ? "fi" : "en")
    onQueryChanged: load()

    // in a panel: an icon; click to open the full view
    compactRepresentation: Kirigami.Icon {
        source: "weather-showers-scattered"
        active: compactMouse.containsMouse
        MouseArea {
            id: compactMouse
            anchors.fill: parent
            hoverEnabled: true
            onClicked: root.expanded = !root.expanded
        }
    }

    fullRepresentation: Item {
        Layout.minimumWidth: Kirigami.Units.gridUnit * 14
        Layout.minimumHeight: Kirigami.Units.gridUnit * 9
        Layout.preferredWidth: Kirigami.Units.gridUnit * 20
        Layout.preferredHeight: column.implicitHeight + Kirigami.Units.largeSpacing * 2

        ColumnLayout {
            id: column
            anchors.fill: parent
            anchors.margins: Kirigami.Units.smallSpacing
            spacing: Kirigami.Units.smallSpacing

            RowLayout {
                Layout.fillWidth: true
                PlasmaComponents.Label {
                    text: "🍄 " + root.tr("Best bets")
                    font.bold: true
                    font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.15
                    Layout.fillWidth: true
                }
                PlasmaComponents.ToolButton {
                    icon.name: "view-refresh"
                    onClicked: root.load()
                    QQC2.ToolTip.text: root.tr("Refresh")
                    QQC2.ToolTip.visible: hovered
                }
                PlasmaComponents.ToolButton {
                    icon.name: "internet-web-browser"
                    onClicked: Qt.openUrlExternally(root.server)
                    QQC2.ToolTip.text: root.tr("Open Forage Log")
                    QQC2.ToolTip.visible: hovered
                }
            }

            PlasmaComponents.Label {
                visible: root.problem !== ""
                text: root.problem
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
                opacity: 0.8
            }

            // best bets
            Repeater {
                model: root.info ? root.info.bets : []
                delegate: RowLayout {
                    required property var modelData
                    required property int index
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    Rectangle {
                        Layout.preferredWidth: Kirigami.Units.gridUnit * (index === 0 ? 1 : 0.7)
                        Layout.preferredHeight: Layout.preferredWidth
                        Layout.alignment: Qt.AlignTop
                        Layout.topMargin: 3
                        radius: width / 2
                        color: modelData.color
                        border.color: Qt.rgba(0, 0, 0, 0.35)
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0
                        PlasmaComponents.Label {
                            Layout.fillWidth: true
                            text: "<b>" + modelData.species + "</b> " + root.tr("at") + " <b>" + modelData.place + "</b>"
                            textFormat: Text.StyledText
                            font.pointSize: Kirigami.Theme.defaultFont.pointSize * (index === 0 ? 1.1 : 1)
                            elide: Text.ElideRight
                        }
                        PlasmaComponents.Label {
                            Layout.fillWidth: true
                            text: modelData.why
                            wrapMode: Text.WordWrap
                            font: Kirigami.Theme.smallFont
                            opacity: 0.75
                            maximumLineCount: 2
                            elide: Text.ElideRight
                        }
                    }
                }
            }

            // nothing in season
            PlasmaComponents.Label {
                visible: root.info !== null && root.info.bets.length === 0
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                opacity: 0.85
                text: !root.info ? "" : (root.info.nextUp
                      ? root.tr("Nothing in season right now. Next up: %1 from about %2 (in %3 days).").arg(root.info.nextUp.species).arg(root.info.nextUp.from).arg(root.info.nextUp.inDays)
                      : root.tr("Nothing in season according to your log."))
            }

            Kirigami.Separator {
                Layout.fillWidth: true
                Layout.topMargin: Kirigami.Units.smallSpacing
                visible: root.info !== null
            }

            // conditions at the most-visited places
            GridLayout {
                visible: root.info !== null
                Layout.fillWidth: true
                columns: 4
                columnSpacing: Kirigami.Units.largeSpacing
                rowSpacing: 2

                PlasmaComponents.Label { text: root.tr("Place"); font: Kirigami.Theme.smallFont; opacity: 0.7; Layout.fillWidth: true; Layout.row: 0; Layout.column: 0 }
                PlasmaComponents.Label { text: "🌧 14 d"; font: Kirigami.Theme.smallFont; opacity: 0.7; Layout.alignment: Qt.AlignRight; Layout.row: 0; Layout.column: 1 }
                PlasmaComponents.Label { text: "🌡 7 d"; font: Kirigami.Theme.smallFont; opacity: 0.7; Layout.alignment: Qt.AlignRight; Layout.row: 0; Layout.column: 2 }
                PlasmaComponents.Label { text: root.tr("next 7 d"); font: Kirigami.Theme.smallFont; opacity: 0.7; Layout.alignment: Qt.AlignRight; Layout.row: 0; Layout.column: 3 }

                Repeater {
                    model: root.info ? root.info.places : []
                    delegate: PlasmaComponents.Label {
                        required property var modelData
                        required property int index
                        text: modelData.name
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                        Layout.row: 1 + index
                        Layout.column: 0
                    }
                }
                Repeater {
                    model: root.info ? root.info.places : []
                    delegate: PlasmaComponents.Label {
                        required property var modelData
                        required property int index
                        text: root.num(modelData.rain14, " mm")
                        Layout.alignment: Qt.AlignRight
                        Layout.row: 1 + index
                        Layout.column: 1
                    }
                }
                Repeater {
                    model: root.info ? root.info.places : []
                    delegate: PlasmaComponents.Label {
                        required property var modelData
                        required property int index
                        text: root.num(modelData.temp7, " °C")
                        Layout.alignment: Qt.AlignRight
                        Layout.row: 1 + index
                        Layout.column: 2
                    }
                }
                Repeater {
                    model: root.info ? root.info.places : []
                    delegate: PlasmaComponents.Label {
                        required property var modelData
                        required property int index
                        text: root.num(modelData.rainNext7, " mm")
                        Layout.alignment: Qt.AlignRight
                        Layout.row: 1 + index
                        Layout.column: 3
                    }
                }
            }

            PlasmaComponents.Label {
                visible: root.info !== null
                text: root.info ? root.tr("Updated %1").arg(root.info.updated) : ""
                font: Kirigami.Theme.smallFont
                opacity: 0.55
                Layout.fillWidth: true
            }
            Item { Layout.fillHeight: true }
        }
    }
}
