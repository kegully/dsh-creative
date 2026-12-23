/**
 * 工作台内存状态。
 * 这里只保存当前会话的图片、产品信息与宣传内容，不负责 DOM 渲染或模型调用。
 * 后续接入模型时，可直接把 snapshot() 的结果作为请求上下文。
 */

const hasOwn = (object, key) => Object.prototype.hasOwnProperty.call(object, key);

export function createEmptyImage() {
  return {
    status: 'empty',
    file: null,
    objectUrl: null,
    name: '',
    size: 0,
    type: '',
    width: 0,
    height: 0,
    imageId: null,
    remoteUrl: null
  };
}

export function createInitialState() {
  return {
    image: createEmptyImage(),
    product: {
      name: '',
      category: '',
      appearance: '',
      colors: '',
      culture: '',
      sellingPoints: ''
    },
    promo: {
      title: '',
      slogan: '',
      audience: '',
      extra: ''
    }
  };
}

export function createStore() {
  let state = createInitialState();

  return {
    getState() {
      return state;
    },

    snapshot() {
      return {
        image: { ...state.image },
        product: { ...state.product },
        promo: { ...state.promo }
      };
    },

    setImage(image) {
      state = { ...state, image: { ...image } };
    },

    clearImage() {
      state = { ...state, image: createEmptyImage() };
    },

    updateField(group, field, value) {
      if (group === 'image' || !hasOwn(state, group) || !hasOwn(state[group], field)) {
        return;
      }

      state = {
        ...state,
        [group]: {
          ...state[group],
          [field]: value
        }
      };
    }
  };
}
