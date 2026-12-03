import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami
import org.kde.kcmutils as KCM

KCM.SimpleKCM {
    property alias cfg_serverUrl: serverUrl.text
    property alias cfg_bets: bets.value
    property alias cfg_places: places.value

    Kirigami.FormLayout {
        QQC2.TextField {
            id: serverUrl
            Kirigami.FormData.label: i18n("Forage Log server:")
            placeholderText: "http://localhost:8765"
        }
        QQC2.SpinBox {
            id: bets
            Kirigami.FormData.label: i18n("Best bets shown:")
            from: 1
            to: 5
        }
        QQC2.SpinBox {
            id: places
            Kirigami.FormData.label: i18n("Places shown:")
            from: 1
            to: 8
        }
    }
}
