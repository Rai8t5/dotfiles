// ============================================================================
//  Lightweight Glass — SDDM login theme
//  Imports target Qt 5.15 / QtQuick 2 (sddm-greeter on this system is linked
//  against libQt5Quick, and Qt5 here has no QtQuick.Controls 2), so every
//  control below is built from plain QtQuick primitives + QtQuick.Layouts.
//
//  Memory notes
//   * No QtGraphicalEffects, no shader blurs, no animated backgrounds.
//   * The wallpaper is decoded asynchronously and capped to the screen size
//     with sourceSize, so the decoded texture never exceeds the screen size.
//   * "Frosted glass" is faked with a single semi-transparent Rectangle and a
//     1px border — zero extra GPU passes.
//   * Animations are limited to short opacity / scale / colour transitions on
//     individual controls (no full-screen animations).
// ============================================================================

import QtQuick 2.15
import QtQuick.Window 2.15
import QtQuick.Layouts 1.15

Rectangle {
    id: root

    // ------------------------------------------------------------------ config
    // theme.conf is exposed by the greeter as `config` (read with QSettings/INI).
    readonly property string backgroundFile: config.Background ? String(config.Background) : "background.jpg"
    readonly property color clockColor: config.ClockColor ? config.ClockColor : "#F5F3EF"
    readonly property color accentColor: config.AccentColor ? config.AccentColor : "#F0A64A"
    readonly property string uiFont: config.FontFamily ? String(config.FontFamily) : "Noto Sans"

    // Shared glass palette (cheap frosted-glass substitute).
    readonly property color glassColor: "#80121212"
    readonly property color glassBorder: "#33FFFFFF"

    // Scale factor: 1.0 at 1920x1080, clamped so 720p/small screens stay usable.
    readonly property real s: Math.max(0.7, Math.min(width / 1920, height / 1080))

    width: Screen.width
    height: Screen.height
    color: "#0B0B0D"
    focus: true

    // -------------------------------------------------------------- state/logic
    property date now: new Date()
    property bool busy: false
    property string statusMessage: ""
    property bool statusIsError: false
    property int userIndex: 0
    property int sessionIndex: 0
    property bool ready: false

    function pad2(n) {
        return n < 10 ? "0" + n : "" + n;
    }

    readonly property string clockText: pad2(now.getHours()) + ":" + pad2(now.getMinutes())
    readonly property string dateText: {
        // Localised "Friday, December 17" (Qt 5's formatDateTime has no locale overload).
        var loc = Qt.locale();
        return loc.dayName(now.getDay(), Locale.LongFormat) + ", "
             + loc.monthName(now.getMonth(), Locale.LongFormat) + " "
             + now.getDate();
    }

    // Only one 1-second timer updates the clock labels (no per-frame work).
    Timer {
        interval: 1000
        repeat: true
        running: true
        onTriggered: root.now = new Date()
    }

    // ================================================================ wallpaper
    // `source` is resolved relative to Main.qml, i.e.
    //   /usr/share/sddm/themes/lightweight-glass/background.jpg
    // sourceSize keeps the decoded texture at screen resolution instead of
    // letting Qt allocate whatever size the source file happens to be.
    Image {
        id: wallpaper
        anchors.fill: parent
        source: root.backgroundFile
        asynchronous: true
        cache: true
        smooth: true
        mipmap: false
        fillMode: Image.PreserveAspectCrop
        sourceSize.width: Screen.width
        sourceSize.height: Screen.height

        // If a custom Background= in theme.conf is unreadable, fall back to background.jpg.
        onStatusChanged: {
            if (status === Image.Error && root.backgroundFile !== "background.jpg") {
                source = "background.jpg";
            }
        }
    }

    // Static contrast scrim (vertex gradient only — no shaders, no blur).
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.00; color: "#73000000" }
            GradientStop { position: 0.28; color: "#1F000000" }
            GradientStop { position: 0.58; color: "#14000000" }
            GradientStop { position: 0.80; color: "#4D000000" }
            GradientStop { position: 1.00; color: "#A6000000" }
        }
    }

    // ================================================================ clock/date
    Item {
        id: clockBlock
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.leftMargin: Math.round(root.width * 0.05)
        anchors.topMargin: Math.round(root.height * 0.065)
        width: clockColumn.width
        height: clockColumn.height

        Column {
            id: clockColumn
            spacing: Math.round(4 * root.s)

            // Large thin digital clock with a soft drop-shadow twin underneath.
            Item {
                width: clockFace.implicitWidth
                height: clockFace.implicitHeight

                Text {
                    x: 0
                    y: Math.round(5 * root.s)
                    text: root.clockText
                    font.family: root.uiFont
                    font.weight: Font.Thin
                    font.pixelSize: Math.round(180 * root.s)
                    color: "#8C000000"
                    renderType: Text.NativeRendering
                }
                Text {
                    id: clockFace
                    text: root.clockText
                    font.family: root.uiFont
                    font.weight: Font.Thin
                    font.pixelSize: Math.round(180 * root.s)
                    color: root.clockColor
                    renderType: Text.NativeRendering
                }
            }

            // "Friday, December 17" with an accent rule and shadow twin.
            Row {
                spacing: Math.round(14 * root.s)

                Rectangle {
                    width: Math.round(46 * root.s)
                    height: Math.max(2, Math.round(3 * root.s))
                    radius: height / 2
                    color: root.accentColor
                    anchors.verticalCenter: parent.verticalCenter
                }

                Item {
                    width: dateFace.implicitWidth
                    height: dateFace.implicitHeight

                    Text {
                        x: 0
                        y: Math.round(2 * root.s)
                        text: root.dateText
                        font.family: root.uiFont
                        font.weight: Font.Normal
                        font.pixelSize: Math.round(34 * root.s)
                        font.letterSpacing: 1.0 * root.s
                        color: "#99000000"
                        renderType: Text.NativeRendering
                    }
                    Text {
                        id: dateFace
                        text: root.dateText
                        font.family: root.uiFont
                        font.weight: Font.Normal
                        font.pixelSize: Math.round(34 * root.s)
                        font.letterSpacing: 1.0 * root.s
                        color: root.clockColor
                        renderType: Text.NativeRendering
                    }
                }
            }
        }
    }

    // ================================================================ login card
    Rectangle {
        id: loginCard
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Math.round(root.height * 0.07)
        width: Math.round(548 * root.s)
        height: cardLayout.implicitHeight + Math.round(44 * root.s)
        radius: Math.round(30 * root.s)

        // Frosted glass: flat semi-transparent dark fill + hairline light border.
        color: "#80121212"
        border.width: 1
        border.color: "#33FFFFFF"

        MouseArea {
            anchors.fill: parent
            onClicked: passwordInput.forceActiveFocus()
        }

        ColumnLayout {
            id: cardLayout
            anchors.fill: parent
            anchors.leftMargin: Math.round(24 * root.s)
            anchors.rightMargin: Math.round(24 * root.s)
            anchors.topMargin: Math.round(22 * root.s)
            anchors.bottomMargin: Math.round(22 * root.s)
            spacing: Math.round(14 * root.s)

            // ---------------------------------------------------- row 1: user + session
            Item {
                Layout.fillWidth: true
                Layout.preferredHeight: Math.round(44 * root.s)

                Row {
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Math.round(12 * root.s)

                    // Avatar disc showing the first letter of the selected user.
                    Rectangle {
                        width: Math.round(42 * root.s)
                        height: width
                        radius: width / 2
                        color: "#26FFFFFF"
                        border.width: 1
                        border.color: "#40FFFFFF"
                        anchors.verticalCenter: parent.verticalCenter

                        Text {
                            anchors.centerIn: parent
                            text: root.userInitial
                            color: root.clockColor
                            font.family: root.uiFont
                            font.pixelSize: Math.round(18 * root.s)
                            font.weight: Font.Medium
                        }
                    }

                    Column {
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Math.round(1 * root.s)

                        Text {
                            text: root.displayName
                            width: Math.min(implicitWidth, Math.round(190 * root.s))
                            elide: Text.ElideRight
                            color: root.clockColor
                            font.family: root.uiFont
                            font.pixelSize: Math.round(17 * root.s)
                            font.weight: Font.Medium
                        }
                        Text {
                            text: root.currentUserName.length > 0 ? "@" + root.currentUserName : qsTr("No users available")
                            width: Math.min(implicitWidth, Math.round(190 * root.s))
                            elide: Text.ElideRight
                            color: "#A6FFFFFF"
                            font.family: root.uiFont
                            font.pixelSize: Math.round(12 * root.s)
                        }
                    }

                    // Compact < > user switcher (only when more than one user exists).
                    Row {
                        visible: root.userCount > 1
                        spacing: Math.round(4 * root.s)
                        anchors.verticalCenter: parent.verticalCenter

                        Repeater {
                            model: ["\u2039", "\u203A"]
                            delegate: Rectangle {
                                width: Math.round(26 * root.s)
                                height: width
                                radius: width / 2
                                color: userArrowMouse.containsMouse ? "#26FFFFFF" : "transparent"
                                Behavior on color { ColorAnimation { duration: 120 } }

                                Text {
                                    anchors.centerIn: parent
                                    text: modelData
                                    color: "#D9FFFFFF"
                                    font.family: root.uiFont
                                    font.pixelSize: Math.round(18 * root.s)
                                }

                                MouseArea {
                                    id: userArrowMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: index === 0 ? root.prevUser() : root.nextUser()
                                }
                            }
                        }
                    }
                }

                // Session selector: click cycles through the available sessions.
                Rectangle {
                    id: sessionPill
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    height: Math.round(32 * root.s)
                    width: sessionRow.implicitWidth + Math.round(24 * root.s)
                    radius: height / 2
                    color: sessionMouse.containsMouse && root.sessionCount > 1 ? "#26FFFFFF" : "#14FFFFFF"
                    border.width: 1
                    border.color: "#26FFFFFF"
                    Behavior on color { ColorAnimation { duration: 130 } }

                    Row {
                        id: sessionRow
                        anchors.centerIn: parent
                        spacing: Math.round(6 * root.s)

                        Text {
                            text: root.currentSessionName.length > 0 ? root.currentSessionName : qsTr("Session")
                            width: Math.min(implicitWidth, Math.round(196 * root.s))
                            elide: Text.ElideRight
                            color: "#D9FFFFFF"
                            font.family: root.uiFont
                            font.pixelSize: Math.round(12 * root.s)
                            font.weight: Font.Medium
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            text: "\u25BE"
                            color: "#B3FFFFFF"
                            font.family: root.uiFont
                            font.pixelSize: Math.round(11 * root.s)
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }

                    MouseArea {
                        id: sessionMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: root.sessionCount > 1 ? Qt.PointingHandCursor : Qt.ArrowCursor
                        onClicked: root.nextSession()
                    }
                }
            }

            // ---------------------------------------------------- row 2: password field
            // Grows subtly (1.0 -> 1.02) and lights up its border on focus.
            Rectangle {
                id: passwordPill
                Layout.fillWidth: true
                Layout.preferredHeight: Math.round(56 * root.s)
                radius: height / 2
                color: passwordInput.activeFocus ? "#B3161619" : "#99101012"
                border.width: 1
                border.color: passwordInput.activeFocus ? root.accentColor : root.glassBorder
                scale: passwordInput.activeFocus ? 1.02 : 1.0

                Behavior on scale { NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }
                Behavior on color { ColorAnimation { duration: 170 } }
                Behavior on border.color { ColorAnimation { duration: 200 } }

                // Lock glyph (Font Awesome glyph from "Symbols Nerd Font").
                Text {
                    anchors.left: parent.left
                    anchors.leftMargin: Math.round(20 * root.s)
                    anchors.verticalCenter: parent.verticalCenter
                    text: "\uF023"
                    font.family: "Symbols Nerd Font"
                    font.pixelSize: Math.round(15 * root.s)
                    color: passwordInput.activeFocus ? root.accentColor : "#80FFFFFF"
                    Behavior on color { ColorAnimation { duration: 200 } }
                }

                // Placeholder (QtQuick's TextInput has no placeholderText property).
                Text {
                    anchors.left: parent.left
                    anchors.leftMargin: Math.round(48 * root.s)
                    anchors.right: loginButton.left
                    anchors.rightMargin: Math.round(10 * root.s)
                    anchors.verticalCenter: parent.verticalCenter
                    text: qsTr("Password")
                    visible: passwordInput.text.length === 0
                    elide: Text.ElideRight
                    color: "#73FFFFFF"
                    font.family: root.uiFont
                    font.pixelSize: Math.round(17 * root.s)
                    font.weight: Font.Normal
                }

                TextInput {
                    id: passwordInput
                    anchors.left: parent.left
                    anchors.leftMargin: Math.round(48 * root.s)
                    anchors.right: loginButton.left
                    anchors.rightMargin: Math.round(10 * root.s)
                    anchors.verticalCenter: parent.verticalCenter
                    height: parent.height
                    verticalAlignment: TextInput.AlignVCenter
                    focus: true
                    selectByMouse: true
                    echoMode: TextInput.Password
                    passwordCharacter: "\u2022"
                    inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                    font.family: root.uiFont
                    font.pixelSize: Math.round(17 * root.s)
                    color: root.clockColor
                    selectionColor: root.accentColor
                    selectedTextColor: "#1A1208"
                    onAccepted: root.doLogin()
                    onTextEdited: root.statusMessage = ""
                    Keys.onEscapePressed: text = ""
                }

                // Circular accent "submit" button inside the pill.
                // Hover: scale 1.0 -> 1.02 and opacity 0.94 -> 1.0.
                Rectangle {
                    id: loginButton
                    anchors.right: parent.right
                    anchors.rightMargin: Math.round(8 * root.s)
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.round(40 * root.s)
                    height: width
                    radius: width / 2
                    color: root.accentColor
                    scale: loginMouse.pressed ? 0.94 : (loginMouse.containsMouse ? 1.02 : 1.0)
                    opacity: loginMouse.containsMouse ? 1.0 : 0.94

                    Behavior on scale { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                    Behavior on opacity { NumberAnimation { duration: 150 } }

                    Text {
                        anchors.centerIn: parent
                        anchors.horizontalCenterOffset: Math.round(1 * root.s)
                        text: "\u2192"
                        color: "#1A1208"
                        font.family: root.uiFont
                        font.pixelSize: Math.round(21 * root.s)
                        font.weight: Font.Medium
                    }

                    MouseArea {
                        id: loginMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.doLogin()
                    }
                }
            }

            // ---------------------------------------------------- row 3: status + power
            Item {
                Layout.fillWidth: true
                Layout.preferredHeight: Math.round(34 * root.s)

                Text {
                    anchors.left: parent.left
                    anchors.right: powerRow.left
                    anchors.rightMargin: Math.round(10 * root.s)
                    anchors.verticalCenter: parent.verticalCenter
                    text: root.statusMessage
                    visible: text.length > 0
                    elide: Text.ElideRight
                    color: root.statusIsError ? "#FF9E8F" : "#CCFFFFFF"
                    font.family: root.uiFont
                    font.pixelSize: Math.round(13 * root.s)
                    font.weight: Font.Medium
                }

                Row {
                    id: powerRow
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Math.round(8 * root.s)

                    Repeater {
                        model: [
                            { glyph: "\uF021", danger: false },   // restart (fa-refresh)
                            { glyph: "\u23FB", danger: true }     // power off
                        ]
                        delegate: Rectangle {
                            width: Math.round(34 * root.s)
                            height: width
                            radius: width / 2
                            color: powerMouse.containsMouse
                                   ? (modelData.danger ? "#40E5484D" : "#33FFFFFF")
                                   : "#14FFFFFF"
                            border.width: 1
                            border.color: powerMouse.containsMouse
                                          ? (modelData.danger ? "#80FF6B6B" : "#40FFFFFF")
                                          : "#1FFFFFFF"
                            scale: powerMouse.containsMouse ? 1.06 : 1.0

                            Behavior on scale { NumberAnimation { duration: 130; easing.type: Easing.OutCubic } }
                            Behavior on color { ColorAnimation { duration: 130 } }
                            Behavior on border.color { ColorAnimation { duration: 130 } }

                            Text {
                                anchors.centerIn: parent
                                text: modelData.glyph
                                color: powerMouse.containsMouse && modelData.danger ? "#FFB3AD" : "#D9FFFFFF"
                                font.family: "Symbols Nerd Font"
                                font.pixelSize: Math.round(15 * root.s)
                            }

                            MouseArea {
                                id: powerMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    if (modelData.danger)
                                        sddm.powerOff();
                                    else
                                        sddm.reboot();
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // ============================================================ model probes
    // SDDM's userModel / sessionModel only expose data inside delegates, so two
    // 1x1 transparent ListViews (one live delegate each) publish the currently
    // selected user name and session name to the UI above. Cost: two Items.
    ListView {
        id: userProbe
        width: 1
        height: 1
        opacity: 0
        enabled: false
        interactive: false
        model: userModel
        currentIndex: root.userIndex
        delegate: Item {
            width: 1
            height: 1
            property string userName: model.name
            property string userRealName: model.realName || ""
        }
    }

    ListView {
        id: sessionProbe
        width: 1
        height: 1
        opacity: 0
        enabled: false
        interactive: false
        model: sessionModel
        currentIndex: root.sessionIndex
        delegate: Item {
            width: 1
            height: 1
            property string sessionName: model.name
        }
    }

    readonly property var currentUserItem: userProbe.currentItem
    readonly property var currentSessionItem: sessionProbe.currentItem
    readonly property int userCount: userModel ? userModel.count : 0
    readonly property int sessionCount: sessionModel ? sessionModel.count : 0
    readonly property string currentUserName: currentUserItem ? currentUserItem.userName : ""
    readonly property string currentRealName: currentUserItem ? currentUserItem.userRealName : ""
    readonly property string currentSessionName: currentSessionItem ? currentSessionItem.sessionName : ""
    readonly property string displayName: currentRealName.length > 0
                                          ? currentRealName
                                          : (currentUserName.length > 0 ? currentUserName : qsTr("User"))
    readonly property string userInitial: {
        var n = currentRealName.length > 0 ? currentRealName : currentUserName;
        return n.length > 0 ? n.charAt(0).toUpperCase() : "?";
    }

    // ------------------------------------------------------------------ actions
    function doLogin() {
        if (root.busy)
            return;
        if (root.currentUserName.length === 0) {
            root.statusIsError = true;
            root.statusMessage = qsTr("No user selected");
            return;
        }
        root.busy = true;
        root.statusIsError = false;
        root.statusMessage = qsTr("Signing in…");
        if (!sddm.login(root.currentUserName, passwordInput.text, root.sessionIndex)) {
            root.busy = false;
            root.statusIsError = true;
            root.statusMessage = qsTr("Login failed");
        }
    }

    function nextUser() {
        if (root.userCount < 2)
            return;
        root.userIndex = (root.userIndex + 1) % root.userCount;
        passwordInput.text = "";
        root.statusMessage = "";
        passwordInput.forceActiveFocus();
    }

    function prevUser() {
        if (root.userCount < 2)
            return;
        root.userIndex = (root.userIndex + root.userCount - 1) % root.userCount;
        passwordInput.text = "";
        root.statusMessage = "";
        passwordInput.forceActiveFocus();
    }

    function nextSession() {
        if (root.sessionCount < 2)
            return;
        root.sessionIndex = (root.sessionIndex + 1) % root.sessionCount;
    }

    Connections {
        target: sddm
        function onLoginSucceeded() {
            root.busy = false;
            root.statusMessage = "";
        }
        function onLoginFailed() {
            root.busy = false;
            root.statusIsError = true;
            root.statusMessage = qsTr("Incorrect password — please try again.");
            passwordInput.text = "";
            passwordInput.forceActiveFocus();
        }
        function onInformationMessage(message) {
            root.busy = false;
            root.statusIsError = true;
            root.statusMessage = message;
        }
    }

    Component.onCompleted: {
        root.userIndex = Math.max(0, userModel.lastIndex);
        root.sessionIndex = Math.max(0, sessionModel.lastIndex);
        root.now = new Date();
        root.ready = true;
        passwordInput.forceActiveFocus();
    }
}
