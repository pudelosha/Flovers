import React from "react";
import { fireEvent, render, within } from "@testing-library/react-native";
import WateringScheduleModal from "../WateringScheduleModal";
import { ScrollView, StyleSheet } from "react-native";

describe("WateringScheduleModal", () => {
  it("keeps X at the standard frame edge while the watering form scrolls", () => {
    const onClose = jest.fn();
    const view = render(<WateringScheduleModal visible pumpIncluded durationSupported deviceId={7}
      onClose={onClose} onScheduleWatering={jest.fn()} />);
    const close = view.getByTestId('app-modal-close');
    const position = StyleSheet.flatten(close.props.style);
    expect(position).toMatchObject({ top: 8, right: 32, position: 'absolute' });
    const scroll = view.UNSAFE_getByType(ScrollView);
    expect(within(scroll).queryByTestId('app-modal-close')).toBeNull();
    fireEvent.scroll(scroll, { nativeEvent: { contentOffset: { x: 0, y: 600 } } });
    expect(StyleSheet.flatten(view.getByTestId('app-modal-close').props.style)).toEqual(position);
    fireEvent.press(view.getByTestId('app-modal-close'));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("passes the selected duration and blocks invalid values", () => {
    const onScheduleWatering = jest.fn();
    const { getByLabelText, getAllByText } = render(
      <WateringScheduleModal visible pumpIncluded durationSupported deviceId={7}
        onClose={jest.fn()} onScheduleWatering={onScheduleWatering} />
    );
    const input = getByLabelText("Watering duration (seconds)");
    fireEvent.changeText(input, "0");
    let buttons = getAllByText("Schedule watering");
    fireEvent.press(buttons[buttons.length - 1]);
    expect(onScheduleWatering).not.toHaveBeenCalled();
    fireEvent.changeText(input, "20");
    buttons = getAllByText("Schedule watering");
    fireEvent.press(buttons[buttons.length - 1]);
    expect(onScheduleWatering).toHaveBeenCalledWith(20);
  });

  it("keeps legacy firmware duration when the board lacks support", () => {
    const onScheduleWatering = jest.fn();
    const { queryByLabelText, getAllByText } = render(
      <WateringScheduleModal visible pumpIncluded deviceId={7}
        onClose={jest.fn()} onScheduleWatering={onScheduleWatering} />
    );
    expect(queryByLabelText("Watering duration (seconds)")).toBeNull();
    const buttons = getAllByText("Schedule watering");
    fireEvent.press(buttons[buttons.length - 1]);
    expect(onScheduleWatering).toHaveBeenCalledWith(undefined);
  });

  it("schedules watering when the device has a pump and no pending task", () => {
    const onScheduleWatering = jest.fn();

    const { getAllByText } = render(
      <WateringScheduleModal
        visible
        pumpIncluded
        deviceId={7}
        deviceName="Bedroom node"
        plantName="Calathea"
        onClose={jest.fn()}
        onScheduleWatering={onScheduleWatering}
      />
    );

    const scheduleTexts = getAllByText("Schedule watering");
    fireEvent.press(scheduleTexts[scheduleTexts.length - 1]);

    expect(onScheduleWatering).toHaveBeenCalledTimes(1);
  });

  it("recalls a pending watering task instead of scheduling a second one", () => {
    const onRecallWatering = jest.fn();

    const { getByText } = render(
      <WateringScheduleModal
        visible
        pumpIncluded
        deviceId={7}
        pendingPumpTask={{
          id: 3,
          source: "manual",
          status: "pending",
          requested_at: "2026-05-13T12:00:00Z",
        }}
        onClose={jest.fn()}
        onScheduleWatering={jest.fn()}
        onRecallWatering={onRecallWatering}
      />
    );

    fireEvent.press(getByText("Recall scheduled watering"));

    expect(onRecallWatering).toHaveBeenCalledTimes(1);
  });
});

it("defaults each newly opened manual schedule to 20 seconds",()=>{
  const onScheduleWatering=jest.fn();
  const props={visible:true,pumpIncluded:true,durationSupported:true,deviceId:7,onClose:jest.fn(),onScheduleWatering};
  const view=render(<WateringScheduleModal {...props}/>);
  expect(view.getByLabelText("Watering duration (seconds)").props.value).toBe("20");
  fireEvent.changeText(view.getByLabelText("Watering duration (seconds)"),"55");
  view.rerender(<WateringScheduleModal {...props} visible={false}/>);
  view.rerender(<WateringScheduleModal {...props}/>);
  expect(view.getByLabelText("Watering duration (seconds)").props.value).toBe("20");
  const buttons=view.getAllByText("Schedule watering");fireEvent.press(buttons[buttons.length-1]);
  expect(onScheduleWatering).toHaveBeenCalledWith(20);
});
